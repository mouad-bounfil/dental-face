from livekit.agents import Agent

from dental_voice.presenter_prompt import PRESENTER_PROMPT


class DentalAgent(Agent):
    def __init__(self):
        super().__init__(instructions=PRESENTER_PROMPT)
