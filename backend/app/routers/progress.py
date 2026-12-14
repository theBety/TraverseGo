# Game loop

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import (
    Milestone,
    StepLog,
    Trail,
    UnlockedMilestone,
    User,
    UserTrail,
    utc_now,
)
from app.json_schemas import ActiveTrailSummary, StepSyncRequest, StepSyncResponse
from app.security import get_current_user

router = APIRouter(prefix="/api", tags=["Progress and game loop"])

KM_PER_STEP = 0.00075 # 0.75 meters per step, which is a common average for adult walking
POINTS_PER_1000_STEPS = 10
MILESTONE_BONUS_POINTS = 50


# Activates a trail for the logged-in user (if they don't have another active one). 
@router.post(
    "/trails/{trail_id}/start",
    response_model=ActiveTrailSummary,
    status_code=status.HTTP_201_CREATED,
)
def start_trail(
    trail_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    trail = db.query(Trail).filter(Trail.id == trail_id).first()
    if not trail:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Trail ID {trail_id} not found.",
        )

    existing_active = (
        db.query(UserTrail)
        .filter(UserTrail.user_id == current_user.id, UserTrail.status == "active")
        .first()
    )
    if existing_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You already have another active trail. Please complete it or abandon it first.",
        )

    new_user_trail = UserTrail(
        user_id=current_user.id,
        trail_id=trail.id,
        current_position=0.0,
        status="active",
        started_at=utc_now(),
    )
    db.add(new_user_trail)
    db.commit()
    db.refresh(new_user_trail)

    # Loads the trail relationship for returning a lightweight ActiveTrailSummary
    created = (
        db.query(UserTrail)
        .options(joinedload(UserTrail.trail))
        .filter(UserTrail.id == new_user_trail.id)
        .first()
    )
    return created

# Abandons the currently active trail for the logged-in user
@router.post("/user-trails/current/abandon")
def abandon_current_trail(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    active_trail = (
        db.query(UserTrail)
        .filter(UserTrail.user_id == current_user.id, UserTrail.status == "active")
        .first()
    )
    if not active_trail:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="You don't have any active trail to abandon.",
        )

    active_trail.status = "abandoned"
    db.commit()
    return {"message": "Active trail has been successfully abandoned."}

# syncs new steps
"""
Steps:
1. Saves / updates steps in step_logs
2. Moves current_position on the active trail
3. Unlocks newly reached milestones
4. Awards points, updates daily streak and potentially marks the trail as 'done'
"""
@router.post("/progress/sync", response_model=StepSyncResponse)
def sync_steps(
    payload: StepSyncRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # 1. Check if the user has an active trail
    active_user_trail = (
        db.query(UserTrail)
        .options(joinedload(UserTrail.trail))
        .filter(UserTrail.user_id == current_user.id, UserTrail.status == "active")
        .first()
    )
    if not active_user_trail:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You don't have any active trail. Please select a trail first.",
        )

    trail = active_user_trail.trail

    # 2. Save or update steps in step_logs for the given date
    step_log = (
        db.query(StepLog)
        .filter(StepLog.user_id == current_user.id, StepLog.date == payload.date)
        .first()
    )
    if step_log:
        step_log.step_count += payload.steps
    else:
        step_log = StepLog(
            user_id=current_user.id,
            date=payload.date,
            step_count=payload.steps,
        )
        db.add(step_log)

    # 3. Convert steps to km and update position (capped at the total trail length)
    old_position = active_user_trail.current_position
    raw_added_km = payload.steps * KM_PER_STEP
    new_position = round(min(old_position + raw_added_km, trail.total_distance_km), 3)
    added_km = round(new_position - old_position, 3)
    active_user_trail.current_position = new_position

    # 4. Check and unlock newly reached milestones
    reached_milestones = (
        db.query(Milestone)
        .filter(
            Milestone.trail_id == trail.id,
            Milestone.km_position <= new_position,
        )
        .order_by(Milestone.km_position)
        .all()
    )

    already_unlocked_ids = {
        row.milestone_id
        for row in db.query(UnlockedMilestone.milestone_id)
        .filter(UnlockedMilestone.user_id == current_user.id)
        .all()
    }

    newly_unlocked_milestones: list[Milestone] = []
    for milestone in reached_milestones:
        if milestone.id not in already_unlocked_ids:
            db.add(
                UnlockedMilestone(
                    user_id=current_user.id,
                    milestone_id=milestone.id,
                )
            )
            newly_unlocked_milestones.append(milestone)

    # 5. Update points and daily streak
    step_points = int((payload.steps / 1000) * POINTS_PER_1000_STEPS)
    milestone_points = len(newly_unlocked_milestones) * MILESTONE_BONUS_POINTS
    current_user.points += step_points + milestone_points

    last_date = current_user.last_active_date
    diff = (payload.date - last_date).days if last_date else None
    match diff:
        case 0:
            pass  # same day, no change to streak
        case 1:
            current_user.current_streak += 1
            current_user.last_active_date = payload.date
        case None:
            current_user.current_streak = 1
            current_user.last_active_date = payload.date
        case d if d > 1:
            current_user.current_streak = 1
            current_user.last_active_date = payload.date

    # 6. Check if the trail is completed
    trail_completed = False
    if new_position >= trail.total_distance_km:
        active_user_trail.status = "done"
        active_user_trail.completed_at = utc_now()
        trail_completed = True

    # 7. Save all changes in a single transaction
    db.commit()
    db.refresh(current_user)
    db.refresh(active_user_trail)

    return StepSyncResponse(
        added_km=added_km,
        current_position=active_user_trail.current_position,
        total_distance_km=trail.total_distance_km,
        trail_completed=trail_completed,
        current_streak=current_user.current_streak,
        points=current_user.points,
        newly_unlocked_milestones=newly_unlocked_milestones,
    )