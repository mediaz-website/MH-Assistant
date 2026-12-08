import 'package:flutter_test/flutter_test.dart';
import 'package:mh_computer_assistant/models/smartwatch.dart';
import 'package:mh_computer_assistant/services/smartwatch_manager.dart';

void main() {
  test('SmartwatchDevice parses Wear OS capabilities dynamically', () {
    final dev = SmartwatchDevice.fromMap({
      'address': 'AA:BB:CC:11:22:33',
      'name': 'Galaxy Watch 6',
      'brand': 'Samsung',
      'model': 'SM-R930',
      'connectionType': 'wear_os',
      'connectionLabel': 'Wear OS Data Layer',
      'isPaired': true,
      'isConnected': true,
      'batteryLevel': 82,
      'adapterName': 'WearOsAdapter',
      'compatibilityStatus': 'Full (Wear OS + Mic)',
      'supportedControls': ['Start Voice Chat', 'Emergency Stop'],
      'capabilities': {
        'watchAppInstallSupported': true,
        'remoteCommandSupported': true,
        'microphoneInputSupported': true,
        'speakerOutputSupported': true,
        'mediaControlSupported': true,
        'notificationActionsSupported': true,
        'batteryStatusSupported': true,
        'backgroundConnectionSupported': true,
        'directNetworkSupported': true,
      },
    });

    expect(dev.brand, 'Samsung');
    expect(dev.batteryLevel, 82);
    expect(dev.capabilities.watchAppInstallSupported, isTrue);
    expect(dev.capabilities.microphoneInputSupported, isTrue);
    expect(dev.capabilities.directNetworkSupported, isTrue);
  });

  test('SmartwatchManager selects preferred watch across closed-ecosystem watches', () {
    final mgr = SmartwatchManager();
    final closedWatch = SmartwatchDevice.fromMap({
      'address': '11:22:33:44:55:66',
      'name': 'Amazfit GTR 4',
      'brand': 'Amazfit',
      'model': 'A2166',
      'connectionType': 'notification_bridge',
      'connectionLabel': 'Notification & Media Bridge',
      'isPaired': true,
      'isConnected': false,
      'adapterName': 'ManufacturerBridgeAdapter',
      'compatibilityStatus': 'Phone-Mediated (Notifications & Media)',
      'capabilities': {
        'watchAppInstallSupported': false,
        'remoteCommandSupported': true,
        'microphoneInputSupported': false,
        'speakerOutputSupported': false,
        'mediaControlSupported': true,
        'notificationActionsSupported': true,
        'batteryStatusSupported': false,
        'backgroundConnectionSupported': true,
        'directNetworkSupported': false,
      },
    });

    mgr.selectPreferredWatch(closedWatch);
    expect(mgr.preferredWatch?.brand, 'Amazfit');
    expect(mgr.preferredWatch?.capabilities.watchAppInstallSupported, isFalse);
    expect(mgr.preferredWatch?.capabilities.notificationActionsSupported, isTrue);
    mgr.dispose();
  });
}
