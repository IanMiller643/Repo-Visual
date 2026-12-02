from fastapi import APIRouter, Depends
from sqlmodel import Session, select

from app import crud
from app.api.deps import get_db
from app.models import User
from app.schemas import UserCreate, UserPublic

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/", response_model=list[UserPublic])
def read_users(session: Session = Depends(get_db)):
    # talks to the database directly -> route-direct-db finding
    return session.exec(select(User)).all()


@router.post("/", response_model=UserPublic)
def create_user(user_in: UserCreate, session: Session = Depends(get_db)):
    return crud.create_user(session=session, user_in=user_in)


@router.get("/{user_id}", response_model=UserPublic)
def read_user(user_id: int, session: Session = Depends(get_db)):
    return crud.get_user(session=session, user_id=user_id)
