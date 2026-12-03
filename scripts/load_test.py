"""Load test: N concurrent users against all six running services (default N = 100).

Usage (services running, demo data seeded):
    python -m scripts.load_test                    # 100 users, 60 s of mixed browsing
    python -m scripts.load_test --users 100 --duration 120

Phases (setup is not measured):
  setup        create N student accounts and log them in; create a published event
               with seats for 60% of the users, starting in 30 minutes
  1 register   all N users register for that event at the same moment: exactly the
               number of seats must succeed (capacity holds under load)
  2 check-in   10 organiser "scanners" check in every issued ticket concurrently
               (each check-in also queues a background PDF certificate)
  3 browse     every user keeps doing realistic requests (clubs, events, seats,
               tickets, certificates, feedback...) with 0.5-2 s pauses for --duration s
  clean-up     the load-test event is cancelled (cascade: registrations, bookings)

Results are compared with the SRS targets; the exit code is 1 if a target is missed,
if more than 1% of requests fail, or if capacity was exceeded. Load-test accounts
stay in the database; `python -m scripts.init_db --reset` + `seed` removes them.
"""

import argparse
import asyncio
import random
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import httpx

from shared.config import get_settings

API = "/api/v1"
TARGETS_MS = {"normal": 2000, "register": 1000, "check-in": 500, "ticket": 1500}
PASSWORD = "LoadTest123"


class Stats:
    """Collects latencies and failures per action."""

    def __init__(self) -> None:
        self.times: dict[str, list[float]] = defaultdict(list)
        self.errors: dict[str, int] = defaultdict(int)

    def record(self, action: str, ms: float, ok: bool) -> None:
        self.times[action].append(ms)
        if not ok:
            self.errors[action] += 1

    @staticmethod
    def pct(values: list[float], q: float) -> float:
        ordered = sorted(values)
        return ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))]


async def timed(stats: Stats, action: str, coro, expect: tuple[int, ...] = (200,)):
    """Await an HTTP call, record its latency, return the response (or None)."""
    started = time.perf_counter()
    try:
        response = await coro
        ok = response.status_code in expect
    except httpx.HTTPError:
        response, ok = None, False
    stats.record(action, (time.perf_counter() - started) * 1000, ok)
    return response


def url(service: str, path: str) -> str:
    """Full URL of a service endpoint (base URLs come from .env)."""
    settings = get_settings()
    return getattr(settings, f"{service}_service_url") + API + path


def auth(token: str) -> dict[str, str]:
    """Bearer header."""
    return {"Authorization": f"Bearer {token}"}


async def login(client: httpx.AsyncClient, email: str, password: str) -> str:
    """Log in and return the access token."""
    r = await client.post(url("club", "/auth/login"), json={"email": email, "password": password})
    r.raise_for_status()
    return r.json()["access_token"]


async def setup(client: httpx.AsyncClient, users: int) -> dict:
    """Create accounts and the load-test event (not measured)."""
    seed_password = get_settings().seed_default_password
    leader = await login(client, "leader@example.edu", seed_password)
    clubs = (await client.get(url("club", "/clubs?q=computer"), headers=auth(leader))).json()
    club_id = clubs["items"][0]["id"]
    past = (
        await client.get(url("event", "/events?upcoming=false&q=bootcamp"), headers=auth(leader))
    ).json()["items"]

    seats = max(1, int(users * 0.6))
    start = datetime.now(timezone.utc) + timedelta(minutes=30)
    event = (
        await client.post(
            url("event", "/events"),
            headers=auth(leader),
            json={
                "club_id": club_id,
                "title": f"Load Test Seminar {int(time.time())}",
                "description": "Created by scripts/load_test.py",
                "location": "Main Auditorium",
                "start_time": start.isoformat(),
                "end_time": (start + timedelta(hours=2)).isoformat(),
                "capacity": seats,
            },
        )
    ).json()
    await client.post(url("event", f"/events/{event['id']}/publish"), headers=auth(leader))
    await client.post(
        url("attendance", f"/events/{event['id']}/check-in/open"), headers=auth(leader)
    )

    stamp = int(time.time())
    gate = asyncio.Semaphore(20)

    async def make_user(i: int) -> str:
        email = f"load{stamp}-{i}@example.edu"
        async with gate:
            await client.post(
                url("club", "/auth/register"),
                json={
                    "email": email,
                    "full_name": f"Load User {i}",
                    "university_id": f"6{stamp % 10**5:05d}{i:04d}",  # sign-up needs both IDs
                    "national_id": f"7{stamp % 10**5:05d}{i:04d}",
                    "password": PASSWORD,
                },
            )
            return await login(client, email, PASSWORD)

    started = time.perf_counter()
    tokens = await asyncio.gather(*(make_user(i) for i in range(users)))
    print(f"  {users} accounts created and logged in ({time.perf_counter() - started:.1f} s)")
    return {
        "leader": leader,
        "event_id": event["id"],
        "seats": seats,
        "tokens": tokens,
        "past_event_id": past[0]["id"] if past else None,
    }


async def phase_register(client, stats: Stats, ctx: dict) -> list[str]:
    """Everyone registers at once; return the ticket codes that were issued."""

    async def one(token: str):
        return await timed(
            stats,
            "register",
            client.post(
                url("registration", "/registrations"),
                headers=auth(token),
                json={"event_id": ctx["event_id"]},
            ),
            expect=(201, 400),
        )

    responses = await asyncio.gather(*(one(t) for t in ctx["tokens"]))
    created = [r for r in responses if r is not None and r.status_code == 201]
    full = sum(1 for r in responses if r is not None and r.status_code == 400)
    print(f"  {len(created)} registered, {full} told 'event full' (seats: {ctx['seats']})")
    ctx["capacity_ok"] = len(created) == ctx["seats"]
    ctx["registered_tokens"] = [
        t for t, r in zip(ctx["tokens"], responses) if r is not None and r.status_code == 201
    ]
    return [r.json()["ticket"]["ticket_code"] for r in created]


async def phase_check_in(client, stats: Stats, ctx: dict, codes: list[str]) -> None:
    """10 scanners check in all tickets concurrently."""
    queue: asyncio.Queue[str] = asyncio.Queue()
    for code in codes:
        queue.put_nowait(code)

    async def scanner() -> None:
        while not queue.empty():
            code = queue.get_nowait()
            await timed(
                stats,
                "check-in",
                client.post(
                    url("attendance", f"/events/{ctx['event_id']}/check-ins"),
                    headers=auth(ctx["leader"]),
                    json={"ticket_code": code, "method": "qr"},
                ),
                expect=(201,),
            )

    await asyncio.gather(*(scanner() for _ in range(10)))
    summary = (
        await client.get(
            url("attendance", f"/events/{ctx['event_id']}/check-ins/summary"),
            headers=auth(ctx["leader"]),
        )
    ).json()
    print(f"  {summary['checked_in']} of {summary['registered']} checked in")


async def phase_browse(client, stats: Stats, ctx: dict, duration: float) -> None:
    """Every user does realistic requests with think time until time is up."""
    event_id, past_id = ctx["event_id"], ctx["past_event_id"]
    registered = set(ctx["registered_tokens"])
    deadline = time.perf_counter() + duration

    async def user(token: str) -> None:
        headers = auth(token)
        my_registration: int | None = None
        while time.perf_counter() < deadline:
            action = random.choices(
                [
                    "clubs",
                    "events",
                    "event",
                    "seats",
                    "my-registrations",
                    "ticket",
                    "resources",
                    "certificates",
                    "eligibility",
                    "me",
                ],
                weights=[12, 15, 12, 10, 10, 8, 6, 6, 6, 5],
            )[0]
            if action == "clubs":
                await timed(
                    stats, action, client.get(url("club", "/clubs?limit=20"), headers=headers)
                )
            elif action == "events":
                await timed(
                    stats, action, client.get(url("event", "/events?limit=20"), headers=headers)
                )
            elif action == "event":
                await timed(
                    stats, action, client.get(url("event", f"/events/{event_id}"), headers=headers)
                )
            elif action == "seats":
                await timed(
                    stats,
                    action,
                    client.get(url("registration", f"/events/{event_id}/seats"), headers=headers),
                )
            elif action == "my-registrations":
                r = await timed(
                    stats,
                    action,
                    client.get(url("registration", "/registrations/me"), headers=headers),
                )
                if r is not None and r.status_code == 200 and r.json():
                    my_registration = r.json()[0]["id"]
            elif action == "ticket" and token in registered and my_registration:
                await timed(
                    stats,
                    "ticket",
                    client.get(
                        url("registration", f"/registrations/{my_registration}/ticket"),
                        headers=headers,
                    ),
                )
            elif action == "resources":
                await timed(
                    stats, action, client.get(url("resource", "/resources"), headers=headers)
                )
            elif action == "certificates":
                await timed(
                    stats,
                    action,
                    client.get(url("attendance", "/certificates/me"), headers=headers),
                )
            elif action == "eligibility" and past_id:
                await timed(
                    stats,
                    action,
                    client.get(
                        url("feedback", f"/events/{past_id}/survey/eligibility"), headers=headers
                    ),
                )
            elif action == "me":
                await timed(stats, action, client.get(url("club", "/auth/me"), headers=headers))
            await asyncio.sleep(random.uniform(0.5, 2.0))

    await asyncio.gather(*(user(t) for t in ctx["tokens"]))


def report(stats: Stats, wall: float) -> bool:
    """Print a results table; return True if every target is met."""
    total = sum(len(v) for v in stats.times.values())
    errors = sum(stats.errors.values())
    print(
        f"\n{'action':<18}{'requests':>9}{'errors':>8}{'p50 ms':>9}{'p95 ms':>9}{'max ms':>9}"
        f"{'target':>9}  result"
    )
    ok_all = True
    for action in sorted(stats.times):
        values = stats.times[action]
        target = TARGETS_MS.get(action, TARGETS_MS["normal"])
        p95 = Stats.pct(values, 0.95)
        ok = p95 <= target and stats.errors[action] <= 0.01 * len(values)
        ok_all &= ok
        p50 = statistics.median(values)
        print(
            f"{action:<18}{len(values):>9}{stats.errors[action]:>8}{p50:>9.0f}"
            f"{p95:>9.0f}{max(values):>9.0f}{target:>9}  {'OK' if ok else 'MISSED'}"
        )
    print(
        f"\n{total} requests, {errors} errors ({100 * errors / max(total, 1):.2f}%), "
        f"{total / wall:.0f} requests/s over {wall:.0f} s"
    )
    return ok_all and errors <= 0.01 * total


async def services_down(client: httpx.AsyncClient) -> list[str]:
    """Names of services that don't answer /health."""
    settings = get_settings()
    down = []
    for name in ("club", "event", "registration", "attendance", "feedback", "resource"):
        try:
            r = await client.get(getattr(settings, f"{name}_service_url") + "/health", timeout=3)
            if r.status_code != 200:
                down.append(name)
        except httpx.HTTPError:
            down.append(name)
    return down


async def run(users: int, duration: float) -> int:
    """Run all phases."""
    limits = httpx.Limits(max_connections=users * 2, max_keepalive_connections=users)
    async with httpx.AsyncClient(timeout=30, limits=limits) as client:
        down = await services_down(client)
        if down:
            print(
                f"These services are not running: {', '.join(down)}. Start them first "
                "(scripts/run_all.ps1 or run_all.sh)."
            )
            return 1
        print(f"Setup ({users} users)...")
        ctx = await setup(client, users)
        stats = Stats()
        started = time.perf_counter()
        print("Phase 1: simultaneous registration")
        codes = await phase_register(client, stats, ctx)
        print("Phase 2: concurrent check-in (10 scanners)")
        await phase_check_in(client, stats, ctx, codes)
        print(f"Phase 3: {users} users browsing for {duration:.0f} s")
        await phase_browse(client, stats, ctx, duration)
        wall = time.perf_counter() - started
        await client.post(
            url("event", f"/events/{ctx['event_id']}/cancel"),
            headers=auth(ctx["leader"]),
            json={"reason": "load test finished"},
        )
    passed = report(stats, wall)
    print(f"Capacity respected under load: {'yes' if ctx['capacity_ok'] else 'NO'}")
    print("ALL TARGETS MET" if passed and ctx["capacity_ok"] else "SOME TARGETS MISSED")
    return 0 if passed and ctx["capacity_ok"] else 1


def main() -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description="CEMF concurrent-user load test.")
    parser.add_argument("--users", type=int, default=100)
    parser.add_argument("--duration", type=float, default=60, help="seconds of browsing")
    args = parser.parse_args()
    return asyncio.run(run(args.users, args.duration))


if __name__ == "__main__":
    sys.exit(main())
