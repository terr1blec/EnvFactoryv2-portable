import asyncio

import litellm
import pytest
from agents import ModelSettings
from agents.extensions.models.litellm_model import LitellmModel

from src.utils.litellm import DegenGuardLitellmModel


class _Slow(DegenGuardLitellmModel):
    def __init__(self):
        super().__init__(model="slow")

    async def _parent(self, *args, **kwargs):
        await asyncio.sleep(0.2)


@pytest.mark.asyncio
async def test_stalled_request_raises_litellm_timeout(monkeypatch):
    model = _Slow()
    monkeypatch.setattr(LitellmModel, "get_response", _Slow._parent)
    settings = ModelSettings(extra_args={"timeout": 0.01})
    with pytest.raises(litellm.Timeout):
        await model.get_response(None, [], settings, [], None, [], None)
    # The provider still bills a request it never answered; it can only be counted
    assert model.aborted_requests == 1
    assert model.billed["requests"] == 0
