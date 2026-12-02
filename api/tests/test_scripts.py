import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import pytest  # noqa: E402
from sqlmodel import Session, SQLModel, create_engine, select  # noqa: E402

from app.core.security import verify_password  # noqa: E402
from app.models import Checkpoint, Route, RouteCheckpoint, Site, User  # noqa: E402
from qr_sheets import main as qr_main  # noqa: E402
from seed_data import DEMO_USERS  # noqa: E402
from seed_data import main as seed_main  # noqa: E402


def _session(db_url: str) -> Session:
    return Session(create_engine(db_url, connect_args={"check_same_thread": False}))


@pytest.fixture(name="db_url")
def db_url_fixture(tmp_path: Path) -> str:
    return f"sqlite:///{(tmp_path / 'seed.db').as_posix()}"


def test_seed_creates_demo_data(db_url: str) -> None:
    counts = seed_main(db_url)

    assert counts == {
        "users": 3,
        "sites": 2,
        "checkpoints": 8,
        "routes": 2,
        "route_checkpoints": 8,
    }

    with _session(db_url) as session:
        users = session.exec(select(User)).all()
        checkpoints = session.exec(select(Checkpoint)).all()
        assert len(users) == 3
        assert len(session.exec(select(Site)).all()) == 2
        assert len(checkpoints) == 8
        assert len(session.exec(select(Route)).all()) == 2
        assert len(session.exec(select(RouteCheckpoint)).all()) == 8
        assert sorted({site.name for site in session.exec(select(Site)).all()}) == [
            "Harborview Offices",
            "Northgate Plaza",
        ]

    tokens = [checkpoint.qr_token for checkpoint in checkpoints]
    assert len(set(tokens)) == len(tokens)
    assert all(len(token) == 43 for token in tokens)

    by_email = {user.email: user for user in users}
    for _, email, role, password in DEMO_USERS:
        user = by_email[email]
        assert user.role == role
        assert verify_password(password, user.password_hash)


def test_seed_refuses_second_run(db_url: str) -> None:
    seed_main(db_url)

    with pytest.raises(SystemExit):
        seed_main(db_url)

    with _session(db_url) as session:
        assert len(session.exec(select(User)).all()) == 3
        assert len(session.exec(select(Checkpoint)).all()) == 8


def test_qr_sheet_writes_html(db_url: str, tmp_path: Path) -> None:
    seed_main(db_url)
    out = tmp_path / "sheets.html"

    result = qr_main(db_url=db_url, base_url="https://scan.example.invalid", out_path=str(out))

    assert Path(result) == out
    content = out.read_text(encoding="utf-8")
    assert content.count("data:image/png") == 8
    assert "Northgate Plaza" in content
    assert "Harborview Offices" in content
    with _session(db_url) as session:
        tokens = [checkpoint.qr_token for checkpoint in session.exec(select(Checkpoint)).all()]
    assert all(token in content for token in tokens)


def test_qr_sheet_requires_checkpoints(tmp_path: Path) -> None:
    empty_url = f"sqlite:///{(tmp_path / 'empty.db').as_posix()}"
    engine = create_engine(empty_url, connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    engine.dispose()

    with pytest.raises(SystemExit):
        qr_main(db_url=empty_url, out_path=str(tmp_path / "none.html"))

    assert not (tmp_path / "none.html").exists()
