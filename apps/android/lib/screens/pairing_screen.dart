import 'dart:async';
import 'package:material_ui/material_ui.dart';
import '../models/device.dart';
import '../services/mobile_host_service.dart';
import '../services/pairing_service.dart';
import '../services/relay_client.dart';
import '../theme/mh_theme.dart';
import 'qr_scanner_screen.dart';

class PairingScreen extends StatefulWidget {
  final ValueChanged<PairedDevice> onPaired;
  final PairingPayload? initialPayload;
  final PairingService? pairingService;
  final RelayClient? relayClient;

  const PairingScreen({
    super.key,
    required this.onPaired,
    this.initialPayload,
    this.pairingService,
    this.relayClient,
  });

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
  late final PairingService _pairingService;
  Timer? _pollTimer;
  bool _pairingByCode = false;
  bool _isProcessingQr = false;
  PairingFlowState _flowState = PairingFlowState.idle;
  String _pairingStatus = '';
  String _activeDeviceId = '';
  String _activeNonce = '';
  DateTime? _approvalDeadline;

  @override
  void initState() {
    super.initState();
    _pairingService = widget.pairingService ?? PairingService();
    if (widget.initialPayload != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _startHandshakeFromPayload(widget.initialPayload!);
      });
    }
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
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
    try {
      final relay = _relayUrlController.text.trim().isNotEmpty
          ? _relayUrlController.text.trim()
          : MobileHostService.defaultRelayUrl;
      final hostId = _hostIdController.text.trim().isNotEmpty
          ? _hostIdController.text.trim()
          : 'win-host';
      final hostName = _hostNameController.text.trim().isNotEmpty
          ? _hostNameController.text.trim()
          : 'Windows PC';
      // Route Quick Pair through the EXACT same secure PairingService handshake
      // (no legacy pair_lookup or fabricated token shortcuts).
      final payload = PairingPayload(
        hostId: hostId,
        hostName: hostName,
        pairingCode: code,
        relayUrl: relay,
        expiresAt: DateTime.now().toUtc().add(const Duration(minutes: 5)),
      );
      await _startHandshakeFromPayload(payload);
    } finally {
      if (mounted) setState(() => _pairingByCode = false);
    }
  }

  void _setFlow(PairingFlowState state, String message) {
    if (!mounted) return;
    setState(() {
      _flowState = state;
      _pairingStatus = message;
    });
  }

  Future<void> _startHandshakeFromPayload(PairingPayload parsed) async {
    if (_isProcessingQr) return;
    _isProcessingQr = true;
    _pollTimer?.cancel();
    try {
      _setFlow(PairingFlowState.validatingQr, 'Validating QR pairing details...');
      final err = PairingService.validatePayload(parsed);
      if (err != null) {
        _setFlow(PairingFlowState.failed, err);
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(err)));
        }
        return;
      }

      final deviceId =
          'android-${DateTime.now().millisecondsSinceEpoch.toRadixString(36)}';
      final nonce = PairingService.generateNonce();
      _activeDeviceId = deviceId;
      _activeNonce = nonce;
      _approvalDeadline = DateTime.now().toUtc().add(const Duration(minutes: 3));

      setState(() {
        _hostIdController.text = parsed.hostId;
        _hostNameController.text = parsed.hostName;
        _relayUrlController.text = parsed.relayUrl;
        _codeController.text = parsed.pairingCode;
      });

      _setFlow(
        PairingFlowState.sendingRequest,
        'Sending pairing request to ${parsed.hostName}...',
      );
      final req = await _pairingService.submitPairingRequest(
        relayUrl: parsed.relayUrl,
        deviceId: deviceId,
        deviceName: 'Android Phone',
        pairingCode: parsed.pairingCode,
        requestNonce: nonce,
      );
      if (!req.ok) {
        _setFlow(PairingFlowState.failed, req.message);
        if (mounted) {
          ScaffoldMessenger.of(context)
              .showSnackBar(SnackBar(content: Text(req.message)));
        }
        return;
      }

      // Direct QR pairing: host auto-approved valid one-time QR and issued a real CSPRNG token.
      if (req.status == 'approved' && (req.token ?? '').isNotEmpty) {
        await _finalizeApprovedPairing(
          issuedToken: req.token!,
          relayUrl: req.relayUrl ?? parsed.relayUrl,
          hostId: req.hostId ?? parsed.hostId,
          hostName: req.hostName ?? parsed.hostName,
        );
        return;
      }

      _setFlow(
        PairingFlowState.waitingForApproval,
        'Pairing request sent. Please approve this device on your Windows PC.',
      );
      _pollTimer = Timer.periodic(
        const Duration(seconds: 2),
        (_) => _pollApprovalTick(
          relayUrl: req.relayUrl ?? parsed.relayUrl,
          hostId: req.hostId ?? parsed.hostId,
          hostName: req.hostName ?? parsed.hostName,
        ),
      );
    } finally {
      _isProcessingQr = false;
    }
  }

  Future<void> _pollApprovalTick({
    required String relayUrl,
    required String hostId,
    required String hostName,
  }) async {
    if (!mounted || _flowState != PairingFlowState.waitingForApproval) {
      _pollTimer?.cancel();
      return;
    }
    if (_approvalDeadline != null &&
        DateTime.now().toUtc().isAfter(_approvalDeadline!)) {
      _pollTimer?.cancel();
      _setFlow(
        PairingFlowState.failed,
        'Approval timed out. Please scan a fresh QR code on your Windows PC.',
      );
      return;
    }
    final res = await _pairingService.checkPairingStatus(
      relayUrl: relayUrl,
      deviceId: _activeDeviceId,
      requestNonce: _activeNonce,
    );
    if (!mounted) return;
    if (res.status == 'awaiting_approval' || res.status == 'network_retry') {
      return;
    }
    _pollTimer?.cancel();
    if (!res.ok || res.status != 'approved' || (res.token ?? '').isEmpty) {
      _setFlow(PairingFlowState.failed, res.message);
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text(res.message)));
      return;
    }

    await _finalizeApprovedPairing(
      issuedToken: res.token!,
      relayUrl: res.relayUrl ?? relayUrl,
      hostId: res.hostId ?? hostId,
      hostName: res.hostName ?? hostName,
    );
  }

  Future<void> _finalizeApprovedPairing({
    required String issuedToken,
    required String relayUrl,
    required String hostId,
    required String hostName,
  }) async {
    _setFlow(PairingFlowState.approved, 'Approved! Saving secure credential...');
    _setFlow(
      PairingFlowState.savingCredentials,
      'Saving encrypted device credentials...',
    );
    final device = PairedDevice(
      hostId: hostId,
      hostName: hostName,
      relayUrl: relayUrl,
      deviceId: _activeDeviceId,
      token: issuedToken,
      pairedAt: DateTime.now().toUtc(),
    );

    _setFlow(
      PairingFlowState.authenticating,
      'Authenticating credential with $hostName...',
    );
    final verified = await _pairingService.verifyCredential(
      relayUrl: relayUrl,
      deviceId: _activeDeviceId,
      token: issuedToken,
    );
    if (!verified) {
      _setFlow(
        PairingFlowState.failed,
        'Relay authentication failed. Please approve and pair again.',
      );
      return;
    }
    // Clear transient server-side delivery slot only after verified save
    await _pairingService.acknowledgeDelivery(
      relayUrl: relayUrl,
      deviceId: _activeDeviceId,
      requestNonce: _activeNonce,
    );

    // Save verified credential first, then require genuine server-side `auth_ok`
    // before displaying Paired & Connected.
    widget.onPaired(device);
    if (widget.relayClient != null) {
      _setFlow(
        PairingFlowState.authenticating,
        'Connecting to $hostName relay and waiting for auth_ok...',
      );
      final wsOk = await widget.relayClient!.connectAndWaitForAuth(device);
      if (!mounted) return;
      if (!wsOk) {
        _setFlow(
          PairingFlowState.failed,
          'Device saved, but Relay WebSocket authentication failed. Check connection and retry.',
        );
        return;
      }
    }
    _setFlow(PairingFlowState.connected, 'Paired & Connected to $hostName!');
    if (!mounted) return;
    Navigator.of(context).pop();
  }

  void _parseQrJson(String raw, {bool autoSave = false}) {
    final trimmed = raw.trim();
    if (trimmed.isEmpty) return;
    final parsed = PairingPayload.tryParseQrJson(trimmed) ??
        PairingPayload.tryParsePairLink(trimmed);
    if (parsed == null) {
      _setFlow(
        PairingFlowState.failed,
        'Invalid QR code — scan QR from MH Assistant PC.',
      );
      return;
    }
    _startHandshakeFromPayload(parsed);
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
            if (_pairingStatus.isNotEmpty) ...[
              MhSurfaceCard(
                child: Row(
                  children: [
                    Icon(
                      _flowState == PairingFlowState.failed
                          ? Icons.error_outline
                          : _flowState == PairingFlowState.connected
                              ? Icons.verified_user_rounded
                              : Icons.sync_rounded,
                      color: _flowState == PairingFlowState.failed
                          ? Colors.redAccent
                          : _flowState == PairingFlowState.connected
                              ? Colors.greenAccent
                              : Colors.amberAccent,
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        _pairingStatus,
                        style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 12),
            ],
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
