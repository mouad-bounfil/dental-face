"""Run separately: uv run python -m dental_voice.worker dev"""

import asyncio
import json
import logging

from livekit import agents, api
from livekit.agents import APIStatusError, AgentSession, AutoSubscribe, room_io
from livekit.plugins import anam

from dental_voice.agent import DentalAgent
from dental_voice.presenter_prompt import PRESENTER_GENDERS, PRESENTER_NAMES
from dental_voice.providers import create_llm, create_realtime_llm, create_speech
from dental_voice.settings import get_settings

logger = logging.getLogger(__name__)


async def entrypoint(ctx: agents.JobContext):
    settings = get_settings()
    metadata = json.loads(ctx.job.metadata or "{}")
    if metadata.get("version") != 1:
        raise ValueError("Invalid trusted agent dispatch")
    identity = metadata.get("identity", "")
    if not isinstance(identity, str) or not identity.startswith("visitor-"):
        raise ValueError("Invalid participant")
    presenter = metadata.get("presenter")
    if presenter is not None and (not isinstance(presenter, str) or presenter not in PRESENTER_GENDERS):
        raise ValueError("Invalid presenter choice")
    missing = settings.missing_runtime_settings(presenter)
    if missing:
        raise RuntimeError("Missing worker settings: " + ", ".join(missing))
    gender = settings.gender_for(presenter)
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
    session = None
    providers = []

    async def delete_room():
        try:
            await ctx.api.room.delete_room(api.DeleteRoomRequest(room=ctx.room.name))
        except Exception as exc:
            logger.warning("Room cleanup failed: %s", type(exc).__name__)

    async def expire():
        await asyncio.sleep(settings.max_session_seconds)
        await delete_room()
        ctx.shutdown(reason="Maximum session duration reached")

    expiry = asyncio.create_task(expire())

    async def shutdown():
        expiry.cancel()
        await asyncio.gather(expiry, return_exceptions=True)
        if session is not None:
            await session.aclose()
        for provider in providers:
            await provider.aclose()

    ctx.add_shutdown_callback(shutdown)
    try:
        await asyncio.wait_for(ctx.wait_for_participant(identity=identity), timeout=30)
        if settings.voice_mode == "realtime":
            voice = getattr(settings, settings.realtime_voice_setting(presenter))
            model_settings = settings.model_copy(update={"realtime_voice": voice})
            model = create_realtime_llm(model_settings)
            providers.append(model)
            session = AgentSession(llm=model, max_tool_steps=3)
        else:
            speech = create_speech(settings)
            model = create_llm(settings)
            providers.extend([model, speech["stt"], speech["tts"]])
            session = AgentSession(llm=model, max_tool_steps=3, **speech)
        logger.info("Starting %s voice session", settings.voice_mode)
        if settings.avatar_enabled:
            anam_key = settings.anam_api_key.get_secret_value()
            avatar_id = getattr(settings, settings.avatar_setting(presenter))
            avatar_config = {
                "api_key": anam_key,
                "persona_config": anam.PersonaConfig(
                    name=PRESENTER_NAMES[gender],
                    avatarId=avatar_id,
                    avatarModel="cara-4",
                    directorNotes=anam.DirectorNotes(
                        presetStyle="warm",
                        expressivity=0.6,
                    ),
                ),
            }
            async with asyncio.timeout(45):
                if metadata.get("portrait_video") is True:
                    try:
                        await anam.AvatarSession(
                            **avatar_config,
                            session_options=anam.SessionOptions(video_width=768, video_height=1152),
                        ).start(session, room=ctx.room)
                    except APIStatusError as error:
                        if error.status_code != 400:
                            raise
                        logger.warning("Anam rejected portrait video, retrying with default dimensions")
                        await anam.AvatarSession(**avatar_config).start(session, room=ctx.room)
                else:
                    await anam.AvatarSession(**avatar_config).start(session, room=ctx.room)
        await session.start(
            room=ctx.room,
            agent=DentalAgent(),
            record=False,
            room_options=room_io.RoomOptions(
                participant_identity=identity, close_on_disconnect=True, delete_room_on_close=True
            ),
        )
        await session.generate_reply(
            instructions=(
                "Deliver the OPENING from your system instructions. "
                "Identify yourself as the dental office AI assistant and ask how you can help."
            )
        )
    except Exception:
        await delete_room()
        raise


if __name__ == "__main__":
    agents.cli.run_app(
        agents.WorkerOptions(entrypoint_fnc=entrypoint, agent_name=get_settings().agent_name)
    )
