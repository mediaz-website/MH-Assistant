import 'dart:async';
import 'dart:convert';
import 'package:material_ui/material_ui.dart';
import 'package:web_socket_channel/web_socket_channel.dart';
import '../models/device.dart';
import '../services/mobile_host_service.dart';
import '../theme/mh_theme.dart';
import 'qr_scanner_screen.dart';

class PairingScreen extends StatefulWidget {
  final ValueChanged<PairedDevice> onPaired;

  const PairingScreen({super.key, required this.onPaired});

  @override
  State<PairingScreen> createState() => _PairingScreenState();
}

class _PairingScreenState extends State<PairingScreen> {
  final _formKey = GlobalKey<FormState>();
  final _qrController = TextEditingController();
  final _hostIdController = TextEditingController();
  final _hostNameController = TextEditingController(text: 'Windows PC');
  final _relayUrlController =
      TextEditingController(text: 'ws://10.0.2.2:8765');
  final _codeController = TextEditingController();
  final _tokenController = TextEditingController();
  final _quickCodeController = TextEditingController();
  bool _pairingByCode = false;

  @override
  void dispose() {
    _qrController.dispose();
    _hostIdController.dispose();
    _hostNameController.dispose();
    _relayUrlController.dispose();
    _codeController.dispose();
    _tokenController.dispose();
    _quickCodeController.dispose();
    super.dispose();
  }

  Future<void> _pairWithCode() async {
    final code = _quickCodeController.text.trim().toUpperCase();
    if (code.length < 4) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Enter the 6-digit Pairing Code')),
      );
      return;
    }
    setState(() => _pairingByCode = true);
    WebSocketChannel? ch;
    try {
      final sender = 'pair-${DateTime.now().millisecondsSinceEpoch.toRadixString(36)}';
      final target = 'code-${code.toLowerCase()}';
      final relay = MobileHostService.defaultRelayUrl;
      ch = WebSocketChannel.connect(Uri.parse('$relay/ws/$sender'));
      ch.sink.add(jsonEncode({
        'msg_type': 'auth',
        'sender_id': sender,
        'target_id': 'relay',
        'payload': {'token': sender},
      }));

      final completer = Completer<Map<String, dynamic>>();
      final sub = ch.stream.listen((raw) {
        if (raw is! String || completer.isCompleted) return;
        final msg = jsonDecode(raw) as Map<String, dynamic>;
        final mt = msg['msg_type'];
        if (mt == 'auth_ok') {
          ch?.sink.add(jsonEncode({
            'msg_type': 'pair_lookup',
            'sender_id': sender,
            'target_id': target,
            'payload': {'code': code},
          }));
        } else if (mt == 'pair_info') {
          completer.complete((msg['payload'] as Map<String, dynamic>?) ?? {});
        }
      });

      final info = await completer.future.timeout(const Duration(seconds: 8));
      await sub.cancel();
      final hostId = (info['host_id'] as String?) ?? '';
      if (hostId.isEmpty) throw Exception('Invalid host info');
      final device = PairedDevice(
        hostId: hostId,
        hostName: (info['host_name'] as String?) ?? hostId,
        relayUrl: (info['relay_url'] as String?) ?? relay,
        deviceId:
            'android-${DateTime.now().millisecondsSinceEpoch.toRadixString(36)}',
        token: (info['token'] as String?) ?? 'paired-$code',
        pairedAt: DateTime.now().toUtc(),
      );
      if (!mounted) return;
      widget.onPaired(device);
      Navigator.of(context).pop();
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not pair with code $code: $e')),
        );
      }
    } finally {
      await ch?.sink.close();
      if (mounted) setState(() => _pairingByCode = false);
    }
  }

  void _parseQrJson(String raw, {bool autoSave = false}) {
    final parsed = PairingPayload.tryParseQrJson(raw.trim());
    if (parsed == null) {
      if (autoSave && mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Invalid QR code — scan QR from MH Assistant PC')),
        );
      }
      return;
    }
    setState(() {
      _hostIdController.text = parsed.hostId;
      _hostNameController.text = parsed.hostName;
      _relayUrlController.text = parsed.relayUrl;
      _codeController.text = parsed.pairingCode;
    });
    if (autoSave) {
      final code = parsed.pairingCode.trim().toUpperCase();
      final device = PairedDevice(
        hostId: parsed.hostId.trim(),
        hostName: parsed.hostName.trim().isNotEmpty ? parsed.hostName.trim() : 'Windows PC',
        relayUrl: parsed.relayUrl.trim(),
        deviceId: 'android-${DateTime.now().millisecondsSinceEpoch.toRadixString(36)}',
        token: 'paired-$code',
        pairedAt: DateTime.now().toUtc(),
      );
      widget.onPaired(device);
      if (mounted) {
        Navigator.of(context).pop();
      }
      return;
    }
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text('Loaded pairing payload for ${parsed.hostName}')),
    );
  }

  Future<void> _openQrScanner() async {
    final scanned = await Navigator.of(context).push<String>(
      MaterialPageRoute(builder: (_) => const QrScannerScreen()),
    );
    if (scanned != null && mounted) {
      _qrController.text = scanned;
      _parseQrJson(scanned, autoSave: true);
    }
  }

  void _completePairing() {
    if (!_formKey.currentState!.validate()) return;
    final hostId = _hostIdController.text.trim();
    final deviceId =
        'android-${DateTime.now().millisecondsSinceEpoch.toRadixString(36)}';
    final token = _tokenController.text.trim().isNotEmpty
        ? _tokenController.text.trim()
        : 'paired-${_codeController.text.trim().toUpperCase()}';

    final device = PairedDevice(
      hostId: hostId,
      hostName: _hostNameController.text.trim(),
      relayUrl: _relayUrlController.text.trim(),
      deviceId: deviceId,
      token: token,
      pairedAt: DateTime.now().toUtc(),
    );
    widget.onPaired(device);
    Navigator.of(context).pop();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Pair Windows PC')),
      body: Form(
        key: _formKey,
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            MhSurfaceCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Quick Pair with 6-Digit Code',
                    style: Theme.of(context).textTheme.titleSmall?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                  ),
                  const SizedBox(height: 8),
                  TextField(
                    controller: _quickCodeController,
                    textAlign: TextAlign.center,
                    keyboardType: TextInputType.number,
                    maxLength: 8,
                    style: const TextStyle(
                      fontSize: 22,
                      fontWeight: FontWeight.w700,
                      letterSpacing: 4,
                    ),
                    decoration: const InputDecoration(
                      hintText: 'e.g. 482910',
                      counterText: '',
                    ),
                  ),
                  const SizedBox(height: 10),
                  FilledButton.icon(
                    onPressed: _pairingByCode ? null : _pairWithCode,
                    style: FilledButton.styleFrom(
                      minimumSize: const Size(double.infinity, 48),
                    ),
                    icon: Icon(_pairingByCode
                        ? Icons.hourglass_top
                        : Icons.link_rounded),
                    label: Text(
                      _pairingByCode ? 'Connecting...' : 'Pair & Connect',
                    ),
                  ),
                  const SizedBox(height: 12),
                  FilledButton.icon(
                    onPressed: _openQrScanner,
                    style: FilledButton.styleFrom(
                      minimumSize: const Size(double.infinity, 52),
                    ),
                    icon: const Icon(Icons.qr_code_scanner),
                    label: const Text('Scan QR from Laptop'),
                  ),
                  const SizedBox(height: 14),
                  Text(
                    'Or Paste Pair Link / QR JSON',
                    style: Theme.of(context).textTheme.titleSmall?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                  ),
                  const SizedBox(height: 8),
                  TextField(
                    controller: _qrController,
                    maxLines: 2,
                    decoration: const InputDecoration(
                      hintText: 'mhpair://pair?... or {"host_id": ...}',
                    ),
                    onChanged: _parseQrJson,
                  ),
                ],
              ),
            ),
            const SizedBox(height: 14),
            MhSurfaceCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    '2. Host & One-Time Code',
                    style: Theme.of(context).textTheme.titleSmall?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: _hostNameController,
                    decoration: const InputDecoration(labelText: 'PC Name'),
                    validator: (v) =>
                        (v == null || v.trim().isEmpty) ? 'Required' : null,
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: _hostIdController,
                    decoration: const InputDecoration(
                      labelText: 'Host ID',
                      hintText: 'e.g. win-laptop-01',
                    ),
                    validator: (v) =>
                        (v == null || v.trim().isEmpty) ? 'Required' : null,
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: _relayUrlController,
                    decoration: const InputDecoration(labelText: 'Relay URL'),
                    validator: (v) =>
                        (v == null || v.trim().isEmpty) ? 'Required' : null,
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: _codeController,
                    decoration: const InputDecoration(
                      labelText: 'One-Time Pairing Code (8 chars)',
                    ),
                    validator: (v) => (v == null || v.trim().length < 4)
                        ? 'Enter valid pairing code'
                        : null,
                  ),
                  const SizedBox(height: 12),
                  TextFormField(
                    controller: _tokenController,
                    obscureText: true,
                    decoration: const InputDecoration(
                      labelText: 'Issued Device Token (optional for local test)',
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 20),
            FilledButton.icon(
              onPressed: _completePairing,
              style: FilledButton.styleFrom(
                minimumSize: const Size(double.infinity, 52),
              ),
              icon: const Icon(Icons.verified_user_outlined),
              label: const Text('Save & Pair Device'),
            ),
          ],
        ),
      ),
    );
  }
}
