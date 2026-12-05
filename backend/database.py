from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator, Optional

from config import DB_PATH
from models import ProceduralSkill, utc_now_iso


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS skills (
                skill_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                failure_class TEXT NOT NULL,
                origin_domain TEXT NOT NULL,
                modalities_covered TEXT NOT NULL,
                origin_traceback_excerpt TEXT NOT NULL,
                abstract_invariant TEXT NOT NULL,
                reusable_code_pattern TEXT NOT NULL,
                transferable_test_blueprint TEXT NOT NULL,
                structural_tags TEXT NOT NULL,
                status TEXT NOT NULL,
                reused_in_domains TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
                graph_type TEXT NOT NULL,
                domain_name TEXT NOT NULL,
                status TEXT NOT NULL,
                summary_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )


def reset_memory() -> None:
    init_db()
    with get_conn() as conn:
        conn.execute("DELETE FROM skills;")
        conn.execute("DELETE FROM runs;")


def _row_to_skill(row: sqlite3.Row) -> ProceduralSkill:
    return ProceduralSkill(
        skill_id=row["skill_id"],
        title=row["title"],
        failure_class=row["failure_class"],
        origin_domain=row["origin_domain"],
        modalities_covered=json.loads(row["modalities_covered"]),
        origin_traceback_excerpt=row["origin_traceback_excerpt"],
        abstract_invariant=row["abstract_invariant"],
        reusable_code_pattern=row["reusable_code_pattern"],
        transferable_test_blueprint=row["transferable_test_blueprint"],
        structural_tags=json.loads(row["structural_tags"]),
        status=row["status"],
        reused_in_domains=json.loads(row["reused_in_domains"]),
        created_at=row["created_at"],
    )


def upsert_skill(skill: ProceduralSkill) -> ProceduralSkill:
    init_db()
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT reused_in_domains FROM skills WHERE skill_id = ?",
            (skill.skill_id,),
        ).fetchone()
        reused = list(skill.reused_in_domains)
        if existing:
            prev_reused = json.loads(existing["reused_in_domains"])
            for d in prev_reused:
                if d not in reused:
                    reused.append(d)
        conn.execute(
            """
            INSERT INTO skills (
                skill_id, title, failure_class, origin_domain,
                modalities_covered, origin_traceback_excerpt, abstract_invariant,
                reusable_code_pattern, transferable_test_blueprint, structural_tags,
                status, reused_in_domains, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(skill_id) DO UPDATE SET
                title = excluded.title,
                failure_class = excluded.failure_class,
                origin_domain = excluded.origin_domain,
                modalities_covered = excluded.modalities_covered,
                origin_traceback_excerpt = excluded.origin_traceback_excerpt,
                abstract_invariant = excluded.abstract_invariant,
                reusable_code_pattern = excluded.reusable_code_pattern,
                transferable_test_blueprint = excluded.transferable_test_blueprint,
                structural_tags = excluded.structural_tags,
                status = excluded.status,
                reused_in_domains = excluded.reused_in_domains
            """,
            (
                skill.skill_id,
                skill.title,
                skill.failure_class,
                skill.origin_domain,
                json.dumps(skill.modalities_covered),
                skill.origin_traceback_excerpt,
                skill.abstract_invariant,
                skill.reusable_code_pattern,
                skill.transferable_test_blueprint,
                json.dumps(skill.structural_tags),
                skill.status,
                json.dumps(reused),
                skill.created_at,
            ),
        )
    skill.reused_in_domains = reused
    return skill


def list_skills() -> list[ProceduralSkill]:
    init_db()
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM skills ORDER BY skill_id ASC").fetchall()
    return [_row_to_skill(r) for r in rows]


def get_skill(skill_id: str) -> Optional[ProceduralSkill]:
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM skills WHERE skill_id = ?", (skill_id,)).fetchone()
    return _row_to_skill(row) if row else None


def mark_skill_reused(skill_id: str, domain_name: str) -> None:
    init_db()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT reused_in_domains FROM skills WHERE skill_id = ?",
            (skill_id,),
        ).fetchone()
        if not row:
            return
        reused = json.loads(row["reused_in_domains"])
        if domain_name not in reused:
            reused.append(domain_name)
            conn.execute(
                "UPDATE skills SET reused_in_domains = ? WHERE skill_id = ?",
                (json.dumps(reused), skill_id),
            )


def save_run(run_id: str, graph_type: str, domain_name: str, status: str, summary: dict[str, Any]) -> None:
    init_db()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO runs (run_id, graph_type, domain_name, status, summary_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                status = excluded.status,
                summary_json = excluded.summary_json
            """,
            (run_id, graph_type, domain_name, status, json.dumps(summary), utc_now_iso()),
        )


def get_run(run_id: str) -> Optional[dict[str, Any]]:
    init_db()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    if not row:
        return None
    return {
        "run_id": row["run_id"],
        "graph_type": row["graph_type"],
        "domain_name": row["domain_name"],
        "status": row["status"],
        "summary": json.loads(row["summary_json"]),
        "created_at": row["created_at"],
    }


def list_runs(limit: int = 20) -> list[dict[str, Any]]:
    init_db()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM runs ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "run_id": r["run_id"],
            "graph_type": r["graph_type"],
            "domain_name": r["domain_name"],
            "status": r["status"],
            "summary": json.loads(r["summary_json"]),
            "created_at": r["created_at"],
        }
        for r in rows
    ]
