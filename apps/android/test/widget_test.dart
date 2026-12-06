import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mh_computer_assistant/main.dart';
import 'package:mh_computer_assistant/models/device.dart';
import 'package:mh_computer_assistant/services/secure_store.dart';
import 'package:mh_computer_assistant/services/wake_service.dart';

void main() {
  test('PairingPayload parses valid Windows agent QR JSON and mhpair link', () {
    const raw =
        '{"host_id":"win-01","host_name":"HP EliteBook","pairing_code":"ABCD1234","relay_url":"ws://192.168.1.10:8765"}';
    final parsed = PairingPayload.tryParseQrJson(raw);
    expect(parsed, isNotNull);
    expect(parsed!.hostId, 'win-01');
    expect(parsed.hostName, 'HP EliteBook');
    expect(parsed.pairingCode, 'ABCD1234');

    const link =
        'mhpair://pair?host_id=win-02&host_name=Office&relay_url=ws%3A%2F%2F192.168.1.5%3A8765&code=EFGH5678';
    final parsedLink = PairingPayload.tryParsePairLink(link);
    expect(parsedLink, isNotNull);
    expect(parsedLink!.hostId, 'win-02');
    expect(parsedLink.hostName, 'Office');
    expect(parsedLink.relayUrl, 'ws://192.168.1.5:8765');
    expect(parsedLink.pairingCode, 'EFGH5678');
  });

  testWidgets('Phase 4 app navigation, pairing, keyboard overlay & settings',
      (WidgetTester tester) async {
    tester.view.physicalSize = const Size(412, 915);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final store = InMemoryTokenStore();
    await tester.pumpWidget(
      MhComputerAssistantApp(tokenStore: store, showSplash: false),
    );
    await tester.pumpAndSettle();

    expect(find.text('MH Assistant'), findsWidgets);
    expect(find.text('SHORTCUTS'), findsOneWidget);
    expect(find.byTooltip('Menu'), findsOneWidget);

    // Switch to Devices tab and open Pairing screen
    await tester.tap(find.text('Devices'));
    await tester.pumpAndSettle();
    expect(find.text('PAIRED COMPUTERS (0)'), findsOneWidget);

    await tester.tap(find.text('Pair PC'));
    await tester.pumpAndSettle();

    await tester.enterText(
      find.widgetWithText(TextFormField, 'Host ID'),
      'win-laptop-01',
    );
    await tester.enterText(
      find.widgetWithText(TextFormField, 'One-Time Pairing Code (8 chars)'),
      '1234ABCD',
    );
    await tester.drag(find.byType(ListView), const Offset(0, -400));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Save & Pair Device'));
    await tester.pumpAndSettle();

    expect(find.text('PAIRED COMPUTERS (1)'), findsOneWidget);
    expect(find.text('Windows PC'), findsOneWidget);
    expect(find.text('Fingerbot ON'), findsOneWidget);
    expect(find.text('AC / WoL ON'), findsOneWidget);
    expect(find.byTooltip('Power ON Setup'), findsOneWidget);
    expect(find.textContaining('WoL:'), findsOneWidget);

    final sbHeaders = WakeService.buildSwitchBotHeaders(
      token: 'tok-123',
      secret: 'sec-456',
      timestampMs: '1700000000000',
      nonce: 'n1',
    );
    expect(sbHeaders['Authorization'], 'tok-123');
    expect(sbHeaders['sign'], isNotEmpty);

    // Switch to Remote tab and verify Touch / Voice / Typing toggles + Keyboard Overlay
    await tester.tap(find.text('Remote'));
    await tester.pumpAndSettle();
    expect(find.text('Touch: ON'), findsOneWidget);
    expect(find.text('Touchpad: OFF'), findsOneWidget);
    expect(find.text('Voice: ON'), findsOneWidget);
    expect(find.text('Typing: OFF'), findsOneWidget);
    await tester.tap(find.text('Touchpad: OFF'));
    await tester.pumpAndSettle();
    expect(find.text('Touchpad: ON'), findsOneWidget);
    expect(find.textContaining('CURSOR PAD'), findsOneWidget);
    await tester.tap(find.text('Touch: ON'));
    await tester.pumpAndSettle();
    expect(find.text('Touch: OFF'), findsOneWidget);
    await tester.tap(find.byTooltip('Keyboard Overlay'));
    await tester.pumpAndSettle();
    expect(find.text('ESC'), findsOneWidget);

    // Switch to Settings tab and toggle Dark Mode / Large Touch Targets
    await tester.tap(find.text('Settings'));
    await tester.pumpAndSettle();
    expect(find.text('Dark Monochrome Mode'), findsOneWidget);
    expect(find.text('Large Touch Targets'), findsOneWidget);
  });
}
