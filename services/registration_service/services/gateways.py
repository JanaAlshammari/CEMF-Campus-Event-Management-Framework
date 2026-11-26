"""REST gateways used by the Registration service (defined in ``shared.clients``).

* Event Management: event details, capacity and status (forwards the user's JWT,
  so drafts stay invisible to students and they can't register for them).
* Club & Membership: organiser checks and attendee names.
"""

from shared.clients import ClubGateway, EventGateway, get_club_gateway, get_event_gateway

__all__ = ["ClubGateway", "EventGateway", "get_club_gateway", "get_event_gateway"]
