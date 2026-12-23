"""A question's buttons: check them when the question is asked, carry one out when pressed.

A button's `actions` is an ordinary Home Assistant action sequence and `expect` an ordinary
condition (or list). They are kept as plain JSON in the register, so a question survives a
restart, and are compiled only when needed. The rules (what a press does to the question)
are in register.py.
"""

from __future__ import annotations

import asyncio
import logging
import time
from copy import deepcopy
from typing import Any

import voluptuous as vol

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ConditionError, HomeAssistantError, ServiceValidationError
from homeassistant.helpers import condition, config_validation as cv
from homeassistant.helpers.json import json_dumps
from homeassistant.helpers.script import Script, async_validate_actions_config
from homeassistant.helpers.trace import script_execution_get, trace_clear
from homeassistant.util.json import json_loads

from .bridge import slug
from .const import DEFAULT_EXPECT_SECONDS, DOMAIN, MAX_BUTTONS

_LOGGER = logging.getLogger(__name__)

_secs = vol.All(cv.time_period, lambda td: td.total_seconds())


def _between(low: float, high: float) -> vol.All:
    return vol.All(_secs, vol.Any(0, vol.Range(min=low, max=high)))      # 0 = left empty in the visual editor


BUTTON_SCHEMA = vol.Schema({
    vol.Required("title"): vol.All(cv.string, vol.Length(min=1, max=40)),
    vol.Optional("id"): vol.All(cv.string, vol.Length(min=1, max=60)),
    vol.Optional("actions"): vol.Any(None, list, dict),
    vol.Optional("expect"): vol.Any(None, list, dict),
    vol.Optional("expect_within"): _between(1, 900),
    vol.Optional("remind_after"): _between(60, 7 * 86400),
})
BUTTONS_SCHEMA = vol.All(cv.ensure_list, [BUTTON_SCHEMA], vol.Length(min=1, max=MAX_BUTTONS))


async def _actions(hass: HomeAssistant, raw: Any) -> list:
    return await async_validate_actions_config(hass, cv.SCRIPT_SCHEMA(deepcopy(raw)))


async def _conditions(hass: HomeAssistant, raw: Any) -> list:
    return await condition.async_validate_conditions_config(hass, cv.CONDITIONS_SCHEMA(deepcopy(raw)))


async def prepare(hass: HomeAssistant, buttons: list[dict]) -> list[dict]:
    """The buttons as they are stored. Raises on a mistake now, not when someone presses it."""
    out: list[dict] = []
    for i, b in enumerate(buttons, 1):
        name = b["title"]
        try:
            actions, expect = (json_loads(json_dumps(b.get(f) or None)) for f in ("actions", "expect"))
            if actions:
                await _actions(hass, actions)
            if expect:
                await _conditions(hass, expect)
        except (vol.Invalid, HomeAssistantError, TypeError, ValueError) as err:
            raise ServiceValidationError(f"Button '{name}': {err}") from err
        remind = b.get("remind_after") or None
        if remind and actions:
            raise ServiceValidationError(f"Button '{name}': use actions or remind_after, not both")
        if expect and not actions:
            raise ServiceValidationError(f"Button '{name}': expect needs actions")
        bid = b.get("id") or slug(name) or f"button_{i}"
        if any(o["id"] == bid for o in out):
            raise ServiceValidationError(f"Two buttons have the id '{bid}'; give one of them its own id")
        out.append({"id": bid, "title": name, "actions": actions, "expect": expect,
                    "expect_within": b.get("expect_within") or DEFAULT_EXPECT_SECONDS, "remind_after": remind})
    return out


async def run(hass: HomeAssistant, button: dict, context: Context | None) -> tuple[str, str]:
    """Run a pressed button's actions. → ("done" | "sent" | "failed", why).

    "done": `expect` came true. "sent": no error, and nothing to check it against."""
    try:
        if why := await _run_actions(hass, button, context or Context()):
            return "failed", why
        if not button["expect"]:
            return "sent", ""
        if await _came_true(hass, button["expect"], button["expect_within"]):
            return "done", ""
        return "failed", f"no change after {_span(button['expect_within'])}"
    except (vol.Invalid, HomeAssistantError) as err:
        return "failed", str(err) or type(err).__name__
    except Exception as err:  # noqa: BLE001 — whoever pressed the button must hear that it did not work
        _LOGGER.exception("SB Notify: button '%s' failed", button["title"])
        return "failed", str(err) or type(err).__name__


async def _run_actions(hass: HomeAssistant, button: dict, context: Context) -> str:
    """Why the sequence did not finish, or "" when it did."""
    script = Script(hass, await _actions(hass, button["actions"]), f"button {button['title']}", DOMAIN)
    try:
        trace_clear()        # a condition or `stop` that ends the run raises nothing: it is only noted here
        await script.async_run(context=context)
        return "" if script_execution_get() == "finished" else "it stopped before the last step"
    finally:
        await script.async_unload()


async def _came_true(hass: HomeAssistant, raw: Any, within: float) -> bool:
    checks: list = []
    try:
        for c in await _conditions(hass, raw):
            checks.append(await condition.async_from_config(hass, c))
        end = time.monotonic() + within
        while True:
            try:
                if all(c.async_check() for c in checks):
                    return True
            except ConditionError:       # entity missing or unavailable for now
                pass
            if time.monotonic() >= end:
                return False
            await asyncio.sleep(1)
    finally:
        for c in checks:
            c.async_unload()


def _span(seconds: float) -> str:
    return f"{seconds:.0f} seconds" if seconds < 120 else f"{seconds / 60:.0f} minutes"
