import 'package:image_picker/image_picker.dart';
import 'package:material_ui/material_ui.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'package:permission_handler/permission_handler.dart';

class QrScannerScreen extends StatefulWidget {
  const QrScannerScreen({super.key});

  @override
  State<QrScannerScreen> createState() => _QrScannerScreenState();
}

class _QrScannerScreenState extends State<QrScannerScreen> {
  MobileScannerController? _controller;
  bool _handled = false;
  bool _scanningGallery = false;
  bool _cameraGranted = false;
  bool _checkingPermission = true;

  @override
  void initState() {
    super.initState();
    _ensureCameraPermission();
  }

  Future<void> _ensureCameraPermission() async {
    setState(() => _checkingPermission = true);
    try {
      var status = await Permission.camera.status;
      if (!status.isGranted) {
        status = await Permission.camera.request();
      }
      if (status.isPermanentlyDenied && mounted) {
        await openAppSettings();
      }
      if (mounted) {
        if (status.isGranted && _controller == null) {
          _controller = MobileScannerController(
            detectionSpeed: DetectionSpeed.normal,
            formats: const [BarcodeFormat.qrCode],
          );
        }
        setState(() {
          _cameraGranted = status.isGranted;
          _checkingPermission = false;
        });
      }
    } catch (_) {
      if (mounted) {
        _controller ??= MobileScannerController(
          formats: const [BarcodeFormat.qrCode],
        );
        setState(() {
          _cameraGranted = true;
          _checkingPermission = false;
        });
      }
    }
  }

  @override
  void dispose() {
    _controller?.dispose();
    super.dispose();
  }

  Future<void> _scanFromGallery() async {
    if (_scanningGallery || _handled) return;
    setState(() => _scanningGallery = true);
    try {
      final picker = ImagePicker();
      final picked = await picker.pickImage(source: ImageSource.gallery);
      if (picked == null) return;

      _controller ??= MobileScannerController(
        autoStart: false,
        formats: const [BarcodeFormat.qrCode],
      );
      final capture = await _controller!.analyzeImage(picked.path);
      if (capture != null) {
        for (final barcode in capture.barcodes) {
          final raw = barcode.rawValue;
          if (raw != null && raw.isNotEmpty && mounted) {
            _handled = true;
            Navigator.of(context).pop(raw);
            return;
          }
        }
      }
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('No QR code found in selected image.')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Gallery scan failed: $e')),
        );
      }
    } finally {
      if (mounted) setState(() => _scanningGallery = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Scan Laptop QR Code'),
        actions: [
          IconButton(
            tooltip: 'Pick QR from Gallery',
            onPressed: _scanningGallery ? null : _scanFromGallery,
            icon: const Icon(Icons.photo_library_outlined),
          ),
        ],
      ),
      body: Stack(
        children: [
          if (_checkingPermission)
            const Center(child: CircularProgressIndicator())
          else if (!_cameraGranted || _controller == null)
            Center(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const Icon(Icons.camera_alt_outlined,
                        size: 48, color: Colors.white70),
                    const SizedBox(height: 12),
                    const Text(
                      'Camera permission is needed to scan the laptop QR code.',
                      textAlign: TextAlign.center,
                    ),
                    const SizedBox(height: 14),
                    FilledButton(
                      onPressed: _ensureCameraPermission,
                      child: const Text('Allow Camera'),
                    ),
                  ],
                ),
              ),
            )
          else
            MobileScanner(
              controller: _controller!,
              errorBuilder: (context, error, child) {
                return Center(
                  child: Padding(
                    padding: const EdgeInsets.all(24),
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.error_outline,
                            size: 44, color: Colors.white70),
                        const SizedBox(height: 10),
                        Text(
                          'Camera error: ${error.errorCode.name}\n${error.errorDetails?.message ?? ""}\nYou can still use "Scan QR from Gallery" below.',
                          textAlign: TextAlign.center,
                        ),
                        const SizedBox(height: 12),
                        OutlinedButton(
                          onPressed: () => _controller?.start(),
                          child: const Text('Retry Camera'),
                        ),
                      ],
                    ),
                  ),
                );
              },
              onDetect: (capture) {
                if (_handled) return;
                for (final barcode in capture.barcodes) {
                  final raw = barcode.rawValue;
                  if (raw != null && raw.isNotEmpty) {
                    _handled = true;
                    Navigator.of(context).pop(raw);
                    break;
                  }
                }
              },
            ),
          Align(
            alignment: Alignment.bottomCenter,
            child: Container(
              width: double.infinity,
              padding: const EdgeInsets.all(16),
              color: Colors.black.withValues(alpha: 0.78),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Text(
                    'Point camera at the laptop QR code, or pick a QR screenshot from Gallery.',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: Colors.white),
                  ),
                  const SizedBox(height: 10),
                  FilledButton.icon(
                    onPressed: _scanningGallery ? null : _scanFromGallery,
                    icon: const Icon(Icons.photo_library_outlined),
                    label: Text(
                      _scanningGallery ? 'Scanning...' : 'Scan QR from Gallery',
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }
}
