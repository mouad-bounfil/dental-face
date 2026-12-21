import json
from datetime import timedelta
from uuid import uuid4

from livekit import api

from dental_voice.presenter_prompt import PresenterChoice
from dental_voice.settings import Settings


class CapacityError(Exception):
    pass


class SessionService:
    def __init__(self, settings: Settings):
        self.settings = settings

    def client(self):
        return api.LiveKitAPI(
            self.settings.livekit_url,
            self.settings.livekit_api_key,
            self.settings.livekit_api_secret.get_secret_value(),
        )

    async def create(
        self,
        *,
        portrait_video: bool = False,
        allow_camera: bool = False,
        presenter: PresenterChoice | None = None,
    ) -> dict:
        room = f"dental-voice-dental-{uuid4().hex}"
        identity = f"visitor-{uuid4().hex}"
        job = {"version": 1, "identity": identity}
        if portrait_video:
            job["portrait_video"] = True
        if presenter is not None:
            job["presenter"] = presenter
        metadata = json.dumps(job)
        token = (
            api.AccessToken(
                self.settings.livekit_api_key, self.settings.livekit_api_secret.get_secret_value()
            )
            .with_identity(identity)
            .with_name("Visitor")
            .with_grants(
                api.VideoGrants(
                    room_join=True,
                    room=room,
                    can_publish=True,
                    can_publish_sources=["microphone", "camera"] if allow_camera else ["microphone"],
                    can_subscribe=True,
                    can_publish_data=False,
                )
            )
            .with_ttl(timedelta(seconds=self.settings.token_ttl_seconds))
            .to_jwt()
        )
        async with self.client() as client:
            active = await client.room.list_rooms(api.ListRoomsRequest())
            if (
                sum(item.name.startswith("dental-voice-") for item in active.rooms)
                >= self.settings.max_active_rooms
            ):
                raise CapacityError()
            await client.room.create_room(
                api.CreateRoomRequest(
                    name=room,
                    empty_timeout=60,
                    departure_timeout=15,
                    max_participants=3,
                    agents=[
                        api.RoomAgentDispatch(
                            agent_name=self.settings.agent_name, metadata=metadata
                        )
                    ],
                )
            )
        return {
            "url": self.settings.livekit_url,
            "token": token,
            "room": room,
            "identity": identity,
            "avatar_enabled": self.settings.avatar_enabled,
            "voice_mode": self.settings.voice_mode,
        }

    async def stop(self, room: str):
        prefix = "dental-voice-dental-"
        suffix = room.removeprefix(prefix)
        if (
            not room.startswith(prefix)
            or len(suffix) != 32
            or any(c not in "0123456789abcdef" for c in suffix)
        ):
            raise ValueError("Room is not managed by this assistant")
        async with self.client() as client:
            await client.room.delete_room(api.DeleteRoomRequest(room=room))
