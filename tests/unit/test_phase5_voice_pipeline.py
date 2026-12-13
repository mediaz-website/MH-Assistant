"""Phase 5 tests: Push-to-Talk, Hinglish/English local routing, noise, and cancel."""

from mh_agent.voice_router import VoiceIntentRouter
from mh_protocol import IntentRouteType, VoiceCommandRequest


def test_hinglish_and_english_local_intents():
    router = VoiceIntentRouter()

    res1 = router.parse(
        VoiceCommandRequest(request_id="v1", transcript="Notepad kholo")
    )
    assert res1.route == IntentRouteType.LOCAL_ACTION
    assert res1.action == "launch_app"
    assert res1.params == {"app": "notepad"}

    res2 = router.parse(
        VoiceCommandRequest(request_id="v2", transcript="Please open calculator")
    )
    assert res2.route == IntentRouteType.LOCAL_ACTION
    assert res2.action == "launch_app"
    assert res2.params == {"app": "calc"}

    res3 = router.parse(
        VoiceCommandRequest(request_id="v3", transcript="System status batao")
    )
    assert res3.route == IntentRouteType.LOCAL_ACTION
    assert res3.action == "system_status"

    res4 = router.parse(
        VoiceCommandRequest(request_id="v4", transcript="volume set 45")
    )
    assert res4.route == IntentRouteType.LOCAL_ACTION
    assert res4.action == "set_volume"
    assert res4.params == {"level": 45}


def test_false_activation_noise_cancel_and_ai_routing():
    router = VoiceIntentRouter()

    # Without push-to-talk held -> ignored
    no_ptt = router.parse(
        VoiceCommandRequest(
            request_id="v5",
            transcript="Notepad kholo",
            push_to_talk_confirmed=False,
        )
    )
    assert no_ptt.route == IntentRouteType.UNKNOWN

    # Filler noise
    noise = router.parse(VoiceCommandRequest(request_id="v6", transcript="um"))
    assert noise.route == IntentRouteType.UNKNOWN

    # Cancel
    cancel = router.parse(
        VoiceCommandRequest(request_id="v7", transcript="ruko cancel")
    )
    assert cancel.route == IntentRouteType.CANCEL


def test_dynamic_hindi_hinglish_english_voice_replies():
    router = VoiceIntentRouter()

    # Pure Hindi (Devanagari) -> Hindi reply + hi-IN
    hi_res = router.parse(VoiceCommandRequest(request_id="v8", transcript="नोटपैड खोलो"))
    assert hi_res.reply_lang == "hi-IN"
    assert "खोल" in hi_res.spoken_response

    # Hinglish -> Hinglish reply + en-IN
    hing_res = router.parse(VoiceCommandRequest(request_id="v9", transcript="youtube kholo"))
    assert hing_res.reply_lang == "en-IN"
    assert "kar diya hai" in hing_res.spoken_response

    # Pure English -> English reply + en-IN
    en_res = router.parse(VoiceCommandRequest(request_id="v10", transcript="open youtube"))
    assert en_res.reply_lang == "en-IN"
    assert "Opened Youtube" in en_res.spoken_response

    # Complex multi-step task routes to AI planner
    complex_req = router.parse(
        VoiceCommandRequest(
            request_id="v8",
            transcript="Organize my downloads folder and email the summary report",
        )
    )
    assert complex_req.route == IntentRouteType.AI_PLANNER
    assert complex_req.requires_ai_planner is True
