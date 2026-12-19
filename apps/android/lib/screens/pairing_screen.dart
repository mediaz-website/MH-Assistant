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
  bool _isProcessingQr = false;
  String _pairingStatus = '';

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
      final issuedToken = ((info['token'] as String?) ?? '').trim();
      if (hostId.isEmpty) throw Exception('Invalid host info');
      if (issuedToken.isEmpty || issuedToken.startsWith('paired-')) {
        throw Exception(
          'Host did not issue a valid authenticated device token. Approve pairing on Windows PC first.',
        );
      }
      final device = PairedDevice(
        hostId: hostId,
        hostName: (info['host_name'] as String?) ?? hostId,
        relayUrl: (info['relay_url'] as String?) ?? relay,
        deviceId:
            'android-${DateTime.now().millisecondsSinceEpoch.toRadixString(36)}',
        token: issuedToken,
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
    if (_isProcessingQr) {
      return; // Prevent duplicate simultaneous QR scan callbacks
    }
    _isProcessingQr = true;
    try {
      final parsed = PairingPayload.tryParseQrJson(raw.trim());
      if (parsed == null) {
        if (mounted) {
          setState(() => _pairingStatus = 'Invalid QR code payload.');
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Invalid QR code — scan QR from MH Assistant PC')),
          );
        }
        return;
      }
      // Strictly validate required fields & expiry before accepting QR payload
      if (parsed.hostId.trim().isEmpty ||
          parsed.pairingCode.trim().isEmpty ||
          parsed.relayUrl.trim().isEmpty) {
        if (mounted) {
          setState(() => _pairingStatus = 'QR payload missing required fields.');
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('Incomplete QR code — please regenerate QR on Windows PC')),
          );
        }
        return;
      }
      if (DateTime.now().toUtc().isAfter(parsed.expiresAt.toUtc())) {
        if (mounted) {
          setState(() => _pairingStatus = 'QR code expired. Refresh QR on desktop.');
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(content: Text('QR code expired — generate a new QR on MH Assistant PC')),
          );
        }
        return;
      }
      setState(() {
        _hostIdController.text = parsed.hostId;
        _hostNameController.text = parsed.hostName;
        _relayUrlController.text = parsed.relayUrl;
        _codeController.text = parsed.pairingCode;
        _pairingStatus = 'QR validated for ${parsed.hostName}. Submit pairing request to authenticate.';
      });
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(_pairingStatus)),
        );
      }
    } finally {
      _isProcessingQr = false;
    }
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
    final token = _tokenController.text.trim();
    if (token.isEmpty || token.startsWith('paired-')) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text(
            'A valid issued device token is required. Pair via Windows PC approval first.',
          ),
        ),
      );
      return;
    }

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
                      labelText: 'Issued Device Token (required)',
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
