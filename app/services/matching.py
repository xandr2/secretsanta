"""Draw a distinct, eligible recipient for each Secret Santa participant."""

from collections import deque
from collections.abc import Sequence
from secrets import SystemRandom

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Event, EventStatus, Participant

random = SystemRandom()


async def get_event_for_update(event_id: int, session: AsyncSession) -> Event | None:
    """Serialize participant and matching changes for the same event."""
    statement = select(Event).where(Event.id == event_id)
    if session.get_bind().dialect.name == "sqlite":
        await session.execute(update(Event).where(Event.id == event_id).values(id=Event.id))
    else:
        statement = statement.with_for_update()
    return await session.scalar(statement.execution_options(populate_existing=True))


def derangement_shuffle(items: list[int]) -> list[int]:
    """Perform derangement shuffle ensuring no element maps to itself.

    Args:
        items: List of IDs to shuffle

    Returns:
        List[int]: Shuffled list where no element is in its original position

    Example:
        >>> items = [1, 2, 3, 4]
        >>> result = derangement_shuffle(items)
        >>> assert result[0] != items[0]  # No element matches original position
    """
    if len(items) < 2:
        return items.copy()

    result = items.copy()
    max_attempts = 100

    for _ in range(max_attempts):
        random.shuffle(result)
        # Check if derangement is valid (no element in original position)
        if all(result[i] != items[i] for i in range(len(items))):
            return result

    # Fallback: if we can't find a perfect derangement, try swapping
    result = items.copy()
    for i in range(len(result) - 1):
        j = random.randint(i + 1, len(result) - 1)
        result[i], result[j] = result[j], result[i]

    return result


def find_draw(user_ids: list[int], ignored_by_giver: dict[int, int]) -> dict[int, int] | None:
    """Find a randomized one-to-one assignment, or None if every draw is blocked."""
    if len(user_ids) < 2 or len(set(user_ids)) != len(user_ids):
        return None
    if not ignored_by_giver:
        return dict(zip(user_ids, derangement_shuffle(user_ids)))

    givers = user_ids.copy()
    recipients = user_ids.copy()
    random.shuffle(givers)
    random.shuffle(recipients)
    assignments: dict[int, int] = {}
    giver_by_recipient: dict[int, int] = {}
    for giver in givers:
        if not assign_recipient(giver, recipients, ignored_by_giver, assignments, giver_by_recipient):
            return None
    return assignments


def assign_recipient(
    giver: int,
    recipients: list[int],
    ignored_by_giver: dict[int, int],
    assignments: dict[int, int],
    giver_by_recipient: dict[int, int],
) -> bool:
    """Find a free recipient, reassigning earlier givers along the way if needed."""
    pending_givers = deque([giver])
    reached_from: dict[int, int] = {}
    while pending_givers:
        candidate = pending_givers.popleft()
        ignored = ignored_by_giver.get(candidate)
        for recipient in recipients:
            if recipient == candidate or recipient == ignored or recipient in reached_from:
                continue
            reached_from[recipient] = candidate
            if recipient in giver_by_recipient:
                pending_givers.append(giver_by_recipient[recipient])
                continue

            # Work back from the free recipient to the unassigned giver.
            while True:
                new_giver = reached_from[recipient]
                previous_recipient = assignments.get(new_giver)
                assignments[new_giver] = recipient
                giver_by_recipient[recipient] = new_giver
                if previous_recipient is None:
                    return True
                recipient = previous_recipient
    return False


def can_run_draw(event: Event, participants: Sequence[Participant]) -> bool:
    return (
        event.status == EventStatus.OPEN
        and 2 <= len(participants) == event.target_count
        and all(participant.wishlist_text.strip() for participant in participants)
    )


async def draw_event(event: Event, session: AsyncSession) -> str | None:
    """Draw under the caller's event lock. Return a message if the draw cannot run."""
    participants = (await session.scalars(
        select(Participant)
        .where(Participant.event_id == event.id)
        .execution_options(populate_existing=True)
    )).all()
    if not can_run_draw(event, participants):
        return "The draw needs the full participant count and a wishlist from everyone."

    matching_map = find_draw(
        [participant.user_id for participant in participants],
        {
            participant.user_id: participant.ignored_user_id
            for participant in participants
            if participant.ignored_user_id is not None
        },
    )
    if matching_map is None:
        return "No draw can satisfy all Ignore choices. Ask participants to change or clear a choice, then try again."

    event.status = EventStatus.MATCHED
    for participant in participants:
        participant.santa_for_user_id = matching_map[participant.user_id]

    await session.commit()

    # Trigger notifications (will be handled by bot)
    # Import here to avoid circular dependency
    try:
        from app.bot import send_match_notifications
        await send_match_notifications(event.id, session)
    except Exception as e:
        # Log error but don't fail the matching
        print(f"Error sending notifications: {e}")

    return None

