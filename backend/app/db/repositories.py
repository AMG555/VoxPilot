from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import aiosqlite


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(slots=True)
class VoiceProfileRecord:
    id: str
    name: str
    source: str
    engine_id: str
    language: str
    gender: str | None
    description: str | None
    reference_wav_path: str | None
    reference_transcript: str | None
    embedding: list[float] | None
    metadata: dict[str, str]
    created_at: str


class VoiceRepository:
    """SQLite persistence for imported .voxpersona voices."""

    def __init__(self, conn: aiosqlite.Connection) -> None:
        self._conn = conn

    async def upsert_profile(self, record: VoiceProfileRecord) -> VoiceProfileRecord:
        embedding_json = (
            json.dumps(record.embedding) if record.embedding is not None else None
        )
        metadata_json = json.dumps(record.metadata)
        await self._conn.execute(
            """
            INSERT INTO voice_profiles (
                id, name, source, engine_id, language, gender, description,
                reference_wav_path, reference_transcript, embedding_json,
                metadata_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                engine_id = excluded.engine_id,
                language = excluded.language,
                gender = excluded.gender,
                description = excluded.description,
                reference_wav_path = excluded.reference_wav_path,
                reference_transcript = excluded.reference_transcript,
                embedding_json = excluded.embedding_json,
                metadata_json = excluded.metadata_json
            """,
            (
                record.id,
                record.name,
                record.source,
                record.engine_id,
                record.language,
                record.gender,
                record.description,
                record.reference_wav_path,
                record.reference_transcript,
                embedding_json,
                metadata_json,
                record.created_at,
            ),
        )
        await self._conn.commit()
        return record

    async def list_profiles(self) -> list[VoiceProfileRecord]:
        async with self._conn.execute(
            "SELECT * FROM voice_profiles ORDER BY created_at DESC"
        ) as cursor:
            rows = await cursor.fetchall()
        return [self._row_to_record(row) for row in rows]

    async def get_profile(self, profile_id: str) -> VoiceProfileRecord | None:
        async with self._conn.execute(
            "SELECT * FROM voice_profiles WHERE id = ?",
            (profile_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return self._row_to_record(row) if row is not None else None

    async def delete_profile(self, profile_id: str) -> bool:
        cursor = await self._conn.execute(
            "DELETE FROM voice_profiles WHERE id = ?",
            (profile_id,),
        )
        await self._conn.commit()
        return cursor.rowcount > 0

    @staticmethod
    def _row_to_record(row: aiosqlite.Row) -> VoiceProfileRecord:
        emb_raw = row["embedding_json"]
        embedding: list[float] | None = (
            [float(x) for x in json.loads(emb_raw)] if emb_raw else None
        )
        meta_raw = row["metadata_json"] or "{}"
        metadata: dict[str, str] = {
            str(k): str(v) for k, v in dict(json.loads(meta_raw)).items()
        }
        return VoiceProfileRecord(
            id=str(row["id"]),
            name=str(row["name"]),
            source=str(row["source"]),
            engine_id=str(row["engine_id"]),
            language=str(row["language"]),
            gender=str(row["gender"]) if row["gender"] is not None else None,
            description=str(row["description"]) if row["description"] is not None else None,
            reference_wav_path=(
                str(row["reference_wav_path"]) if row["reference_wav_path"] is not None else None
            ),
            reference_transcript=(
                str(row["reference_transcript"])
                if row["reference_transcript"] is not None
                else None
            ),
            embedding=embedding,
            metadata=metadata,
            created_at=str(row["created_at"]),
        )


class ConversationRepository:
    """SQLite persistence for conversations, messages, citations, and settings."""

    def __init__(self, conn: aiosqlite.Connection) -> None:
        self._conn = conn

    async def create_conversation(
        self,
        conversation_id: str,
        title: str = "New conversation",
        voice_id: str = "kokoro-af_heart",
        language_directive: str = "auto",
        system_prompt: str = "",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        await self._conn.execute(
            """
            INSERT INTO conversations (
                id, title, summary, voice_id, language_directive, system_prompt,
                created_at, updated_at
            )
            VALUES (?, ?, '', ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO NOTHING
            """,
            (
                conversation_id,
                title,
                voice_id,
                language_directive,
                system_prompt[:4000],
                now,
                now,
            ),
        )
        await self._conn.commit()
        conv = await self.get_conversation(conversation_id)
        if conv is None:
            raise RuntimeError(f"Failed to create conversation {conversation_id}")
        return conv

    async def list_conversations(self) -> list[dict[str, Any]]:
        async with self._conn.execute(
            "SELECT * FROM conversations ORDER BY updated_at DESC"
        ) as cursor:
            rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        async with self._conn.execute(
            "SELECT * FROM conversations WHERE id = ?", (conversation_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return dict(row) if row is not None else None

    async def update_conversation(
        self,
        conversation_id: str,
        *,
        title: str | None = None,
        summary: str | None = None,
        voice_id: str | None = None,
        language_directive: str | None = None,
        last_language: str | None = None,
        llm_provider_id: str | None = None,
        llm_model: str | None = None,
        clear_llm_selection: bool = False,
        system_prompt: str | None = None,
    ) -> None:
        updates: list[str] = ["updated_at = ?"]
        params: list[Any] = [utc_now_iso()]
        if title is not None:
            updates.append("title = ?")
            params.append(title[:120])
        if summary is not None:
            updates.append("summary = ?")
            params.append(summary[:2500])
        if system_prompt is not None:
            updates.append("system_prompt = ?")
            params.append(system_prompt[:4000])
        if voice_id is not None:
            updates.append("voice_id = ?")
            params.append(voice_id)
        if language_directive is not None:
            updates.append("language_directive = ?")
            params.append(language_directive)
        if last_language is not None:
            updates.append("last_language = ?")
            params.append(last_language)
        if clear_llm_selection:
            updates.append("llm_provider_id = NULL")
            updates.append("llm_model = NULL")
        elif llm_provider_id is not None and llm_model is not None:
            updates.append("llm_provider_id = ?")
            params.append(llm_provider_id)
            updates.append("llm_model = ?")
            params.append(llm_model)
        params.append(conversation_id)
        await self._conn.execute(
            f"UPDATE conversations SET {', '.join(updates)} WHERE id = ?",
            tuple(params),
        )
        await self._conn.commit()

    async def delete_conversation(self, conversation_id: str) -> bool:
        cursor = await self._conn.execute(
            "DELETE FROM conversations WHERE id = ?", (conversation_id,)
        )
        await self._conn.commit()
        return cursor.rowcount > 0

    async def add_message(
        self,
        *,
        message_id: str,
        conversation_id: str,
        role: str,
        content: str,
        spoken_text: str = "",
        language: str = "en",
        citations: list[dict[str, str]] | None = None,
        llm_provider_id: str | None = None,
        llm_model: str | None = None,
        voice_route: dict[str, Any] | None = None,
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        voice_route_json = json.dumps(voice_route or {})
        attachment_list = list(attachments or [])
        attachments_json = json.dumps(attachment_list)
        await self._conn.execute(
            """
            INSERT INTO messages (
                id, conversation_id, role, content, spoken_text, language,
                llm_provider_id, llm_model, voice_route_json, attachments_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                message_id,
                conversation_id,
                role,
                content,
                spoken_text,
                language,
                llm_provider_id,
                llm_model,
                voice_route_json,
                attachments_json,
                now,
            ),
        )
        for item in citations or []:
            await self._conn.execute(
                """
                INSERT INTO citations (message_id, title, url, domain, snippet)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    message_id,
                    item.get("title", ""),
                    item.get("url", ""),
                    item.get("domain", ""),
                    item.get("snippet", ""),
                ),
            )
        await self._conn.execute(
            "UPDATE conversations SET updated_at = ? WHERE id = ?",
            (now, conversation_id),
        )
        await self._conn.commit()
        return {
            "id": message_id,
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "spoken_text": spoken_text,
            "language": language,
            "llm_provider_id": llm_provider_id,
            "llm_model": llm_model,
            "voice_route": voice_route or {},
            "attachments": attachment_list,
            "citations": citations or [],
            "created_at": now,
        }

    async def get_messages(self, conversation_id: str) -> list[dict[str, Any]]:
        async with self._conn.execute(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
            (conversation_id,),
        ) as cursor:
            msg_rows = await cursor.fetchall()

        results: list[dict[str, Any]] = []
        for row in msg_rows:
            msg = dict(row)
            async with self._conn.execute(
                "SELECT title, url, domain, snippet FROM citations WHERE message_id = ?",
                (msg["id"],),
            ) as cit_cur:
                cit_rows = await cit_cur.fetchall()
            msg["citations"] = [dict(c) for c in cit_rows]
            route_raw = msg.pop("voice_route_json", None) or "{}"
            try:
                msg["voice_route"] = json.loads(str(route_raw))
            except json.JSONDecodeError:
                msg["voice_route"] = {}
            attachments_raw = msg.pop("attachments_json", None) or "[]"
            try:
                parsed_attachments = json.loads(str(attachments_raw))
            except json.JSONDecodeError:
                parsed_attachments = []
            msg["attachments"] = (
                [
                    {
                        "id": str(item.get("id") or ""),
                        "media_type": str(item.get("media_type") or ""),
                        "data_base64": str(item.get("data_base64") or ""),
                        "size_bytes": int(item.get("size_bytes") or 0),
                    }
                    for item in parsed_attachments
                    if isinstance(item, dict)
                    and item.get("media_type")
                    and item.get("data_base64")
                ]
                if isinstance(parsed_attachments, list)
                else []
            )
            results.append(msg)
        return results
