import 'dart:convert';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import '../models/device.dart';

/// Abstraction over secure credential storage for testability and Android Keystore use.
abstract class TokenStore {
  Future<List<PairedDevice>> loadDevices();
  Future<void> saveDevices(List<PairedDevice> devices);
  Future<void> clearAll();
}

/// Production secure storage backed by Android Keystore via `flutter_secure_storage`.
class SecureTokenStore implements TokenStore {
  static const _devicesKey = 'mh_paired_devices_v1';
  final FlutterSecureStorage _storage;

  SecureTokenStore({FlutterSecureStorage? storage})
      : _storage = storage ??
            const FlutterSecureStorage(
              aOptions: AndroidOptions(encryptedSharedPreferences: true),
            );

  @override
  Future<List<PairedDevice>> loadDevices() async {
    final raw = await _storage.read(key: _devicesKey);
    if (raw == null || raw.isEmpty) return [];
    final list = jsonDecode(raw) as List<dynamic>;
    return list
        .map((e) => PairedDevice.fromJson(e as Map<String, dynamic>))
        .toList();
  }

  @override
  Future<void> saveDevices(List<PairedDevice> devices) async {
    final encoded = jsonEncode(devices.map((d) => d.toJson()).toList());
    await _storage.write(key: _devicesKey, value: encoded);
  }

  @override
  Future<void> clearAll() async {
    await _storage.delete(key: _devicesKey);
  }
}

/// In-memory store for isolated widget and unit tests.
class InMemoryTokenStore implements TokenStore {
  List<PairedDevice> _devices = [];

  @override
  Future<List<PairedDevice>> loadDevices() async => List.of(_devices);

  @override
  Future<void> saveDevices(List<PairedDevice> devices) async {
    _devices = List.of(devices);
  }

  @override
  Future<void> clearAll() async {
    _devices = [];
  }
}
