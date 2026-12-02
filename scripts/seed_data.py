"""Seed a demo database with fake users, sites, checkpoints and routes."""

import os
import sys
from pathlib import Path

os.environ.setdefault("JWT_SECRET", "scripts-local")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "api"))

from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.models import Checkpoint, Route, RouteCheckpoint, Site, User  # noqa: E402

DEMO_USERS = (
    ("Guard Demo", "guard@demo.invalid", "guard", "Guard!Demo1"),
    ("Supervisor Demo", "supervisor@demo.invalid", "supervisor", "Supervisor!Demo1"),
    ("Admin Demo", "admin@demo.invalid", "admin", "Admin!Demo1"),
)

# site name -> (route name, interval_minutes, grace_minutes, checkpoint numbers in position order)
SITES = (
    ("Northgate Plaza", ("Night Patrol", 60, 15, (1, 2, 3, 4))),
    ("Harborview Offices", ("Day Check", 120, 30, (2, 1, 4, 3))),
)

CHECKPOINT_NAMES = ("Main Entrance", "Loading Dock", "Stairwell B", "Roof Access")


def _session(db_url: str) -> Session:
    connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
    engine = create_engine(db_url, connect_args=connect_args)
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def main(db_url: str | None = None) -> dict:
    db_url = db_url or os.environ.get("DATABASE_URL") or "sqlite:///./dev.db"
    session = _session(db_url)
    counts = {"users": 0, "sites": 0, "checkpoints": 0, "routes": 0, "route_checkpoints": 0}
    try:
        emails = [email for _, email, _, _ in DEMO_USERS]
        taken = session.exec(select(User.email).where(User.email.in_(emails))).all()
        if taken:
            print(f"refusing to seed: demo users already exist ({', '.join(sorted(taken))})")
            print("point DATABASE_URL at a fresh database file")
            sys.exit(1)

        for name, email, role, password in DEMO_USERS:
            session.add(
                User(name=name, email=email, role=role, password_hash=hash_password(password))
            )
        counts["users"] = len(DEMO_USERS)

        for site_name, (route_name, interval, grace, order) in SITES:
            site = Site(name=site_name)
            session.add(site)
            session.flush()

            checkpoints: list[Checkpoint] = []
            for checkpoint_name in CHECKPOINT_NAMES:
                checkpoint = Checkpoint(site_id=site.id, name=checkpoint_name)
                session.add(checkpoint)
                checkpoints.append(checkpoint)
            session.flush()

            route = Route(
                site_id=site.id,
                name=route_name,
                interval_minutes=interval,
                grace_minutes=grace,
            )
            session.add(route)
            session.flush()

            for position, checkpoint_number in enumerate(order, start=1):
                session.add(
                    RouteCheckpoint(
                        route_id=route.id,
                        checkpoint_id=checkpoints[checkpoint_number - 1].id,
                        position=position,
                    )
                )

            counts["sites"] += 1
            counts["checkpoints"] += len(checkpoints)
            counts["routes"] += 1
            counts["route_checkpoints"] += len(order)

        session.commit()
    finally:
        session.close()

    print(f"seeded {db_url}")
    print("  " + ", ".join(f"{key}={value}" for key, value in counts.items()))
    print("demo logins (fake, dev only):")
    for _, email, _, password in DEMO_USERS:
        print(f"  {email} / {password}")
    return counts


if __name__ == "__main__":
    main()
