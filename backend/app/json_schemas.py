# Pydantic schemas for definition of JSON input/output of API responses, for trailSummary and trailDetail endpoints

import datetime
from typing import Optional

from pydantic import BaseModel, Field, ConfigDict, EmailStr

# MilestoneTagSchema defines the structure of a milestone in the trail detail response.
class MilestoneTagSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    km_position: float
    title: str
    description: str
    latitude: float
    longitude: float
    mapillary_image_url: Optional[str] = None
    is_360: bool = False
    wiki_image_url: Optional[str] = None
    
class TrailSummarySchema(BaseModel):
    id: int
    title: str
    description: str
    total_distance_km: float
    cover_image_url: Optional[str] = None
    
class TrailDetailSchema(TrailSummarySchema):
    # The whole detail of the trail, including all milestones and their infor
    gpx_data: list[list[float]]
    milestones: list[MilestoneTagSchema] = []

# Entry data for registering a new user
class UserCreate(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    email: EmailStr
    password: str = Field(..., min_length=6, max_length=100)
    
# Simplier summary of active trail for the user profile response, without gpx_data
class ActiveTrailSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    trail_id: int
    current_position: float
    status: str
    started_at: datetime.datetime
    trail: TrailSummarySchema

# User profile response returned from the API
class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    email: str
    current_streak: int
    last_active_date: Optional[datetime.date] = None
    points: int
    active_trail: Optional[ActiveTrailSummary] = None

# JWT Bearer token after successful login
class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"

# Synchronization of steps from the mobile app
class StepSyncRequest(BaseModel):
    steps: int = Field(..., gt=0, description="New steps from last sync (> 0)")
    date: datetime.date

# Result of step synchronization including newly unlocked milestones.
class StepSyncResponse(BaseModel):
    added_km: float
    current_position: float
    total_distance_km: float
    trail_completed: bool
    current_streak: int
    points: int
    newly_unlocked_milestones: list[MilestoneTagSchema] = []