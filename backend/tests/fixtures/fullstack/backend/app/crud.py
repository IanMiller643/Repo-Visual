from sqlmodel import Session

from app.models import User
from app.schemas import UserCreate


def create_user(*, session: Session, user_in: UserCreate) -> User:
    user = User(email=user_in.email)
    session.add(user)
    session.commit()
    return user


def get_user(*, session: Session, user_id: int) -> User | None:
    return session.get(User, user_id)
