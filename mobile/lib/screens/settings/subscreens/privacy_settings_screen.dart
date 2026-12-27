// coverage:ignore-file
import 'dart:io';
import 'dart:typed_data';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_symbols_icons/symbols.dart';
import 'package:path/path.dart' as p;
import 'package:share_plus/share_plus.dart';
import 'package:url_launcher/url_launcher.dart';
import '../../../core/constants/app_constants.dart';
import '../../../core/utils/logger.dart';
import '../../../providers/service_providers.dart';
import '../../../services/export_service.dart';
import '../../../widgets/app_snackbar.dart';

class PrivacySettingsScreen extends ConsumerStatefulWidget {
  const PrivacySettingsScreen({super.key});

  @override
  ConsumerState<PrivacySettingsScreen> createState() =>
      _PrivacySettingsScreenState();
}

class _PrivacySettingsScreenState extends ConsumerState<PrivacySettingsScreen> {
  /// From 0 to 1 while an export is being made, otherwise null.
  double? _exportProgress;

  Future<void> _exportData() async {
    if (_exportProgress != null) return;
    setState(() => _exportProgress = 0);
    try {
      final export = await ref
          .read(exportServiceProvider)
          .create(
            onProgress: (value) {
              if (mounted) setState(() => _exportProgress = value);
            },
          );
      if (!mounted) return;
      setState(() => _exportProgress = null);
      await _showExportReady(export);
    } catch (e) {
      logger.e('Data export failed: $e');
      if (!mounted) return;
      setState(() => _exportProgress = null);
      AppSnackBar.showError(
        context,
        message:
            'Could not export your data. Check your connection and try again.',
      );
    }
  }

  Future<void> _showExportReady(DataExport export) async {
    final missing = export.missingFiles;
    final action = await showDialog<Future<void> Function(File)>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Your data is ready'),
        content: Text(
          'The ZIP file has your profile, receipts, items and claims, with '
          'their photos and PDFs. Keep it somewhere safe, because anyone who '
          'has it can read it.'
          '${missing == 0 ? '' : '\n\nMissing from the server: $missing '
                    '${missing == 1 ? 'file' : 'files'}. '
                    'data.json lists what is missing.'}',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, _shareExport),
            child: const Text('Share'),
          ),
          TextButton(
            onPressed: () => Navigator.pop(context, _saveExport),
            child: const Text('Save to phone'),
          ),
        ],
      ),
    );
    if (action == null) return;
    try {
      await action(export.file);
    } catch (e) {
      logger.e('Could not save or share the data export: $e');
      if (!mounted) return;
      AppSnackBar.showError(context, message: 'Could not save the file.');
    }
  }

  Future<void> _shareExport(File file) async {
    await SharePlus.instance.share(ShareParams(files: [XFile(file.path)]));
  }

  /// Lets the user pick a folder.
  Future<void> _saveExport(File file) async {
    final name = p.basename(file.path);
    const mimeType = 'application/zip';
    // The file can be too large to hold in memory.
    final saved = FilePicker.supportsSaveFileFromStream
        ? await FilePicker.saveFileFromStream(
            fileName: name,
            data: file.openRead().map(Uint8List.fromList),
            mimeType: mimeType,
          )
        : await FilePicker.saveFile(
            fileName: name,
            bytes: await file.readAsBytes(),
            mimeType: mimeType,
          );
    if (saved != null && mounted) {
      AppSnackBar.showSuccess(context, message: 'Your data was saved.');
    }
  }

  Future<void> _launchUrl(String url) async {
    final uri = Uri.parse(url);
    if (!await launchUrl(uri, mode: LaunchMode.externalApplication)) {
      // ignore: avoid_print
      print('Could not launch $url');
    }
  }

  Widget _buildSectionCard(
    bool isDark,
    String title,
    IconData icon,
    List<Widget> children,
  ) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(AppDimensions.paddingCard),
      decoration: BoxDecoration(
        color: AppColors.card(isDark),
        borderRadius: BorderRadius.circular(AppDimensions.radiusXL),
        border: Border.all(color: AppColors.border(isDark)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                icon,
                size: AppDimensions.iconMedium,
                color: AppColors.primary,
                weight: AppDimensions.iconWeightHeavy,
              ),
              const SizedBox(width: 10),
              Text(
                title,
                style: AppTextStyles.sectionTitle.copyWith(
                  color: AppColors.textPrimary(isDark),
                ),
              ),
            ],
          ),
          const SizedBox(height: 14),
          ...children,
        ],
      ),
    );
  }

  Widget _buildTapRow(
    bool isDark, {
    required IconData icon,
    required String title,
    required String subtitle,
    required VoidCallback onTap,
  }) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(8),
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 10),
          child: Row(
            children: [
              Icon(
                icon,
                size: AppDimensions.iconMedium,
                weight: AppDimensions.iconWeightBold,
                color: AppColors.textSecondary(isDark),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      title,
                      style: AppTextStyles.listTitle.copyWith(
                        color: AppColors.label(isDark),
                        fontWeight: FontWeight.w500,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      subtitle,
                      style: AppTextStyles.caption.copyWith(
                        color: AppColors.textSecondary(isDark),
                      ),
                    ),
                  ],
                ),
              ),
              Icon(
                Symbols.chevron_right_rounded,
                size: AppDimensions.iconMedium,
                color: AppColors.muted(isDark),
                weight: 600.0,
              ),
            ],
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;

    return Scaffold(
      backgroundColor: AppColors.background(isDark),
      appBar: AppBar(
        title: Text(
          'Data & Privacy',
          style: AppTextStyles.headingLarge.copyWith(
            color: AppColors.textPrimary(isDark),
            fontSize: 20,
          ),
        ),
        backgroundColor: Colors.transparent,
        elevation: 0,
        scrolledUnderElevation: 0,
        iconTheme: IconThemeData(color: AppColors.textPrimary(isDark)),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(
            AppDimensions.paddingPage,
            8,
            AppDimensions.paddingPage,
            40,
          ),
          child: Column(
            children: [
              _buildSectionCard(
                isDark,
                'Your Data',
                Symbols.folder_zip_rounded,
                [
                  _buildTapRow(
                    isDark,
                    icon: Symbols.download_rounded,
                    title: 'Export My Data',
                    subtitle: switch (_exportProgress) {
                      null => 'Get a copy of your receipts and claims',
                      final value =>
                        'Preparing your data… ${(value * 100).round()}%',
                    },
                    onTap: _exportData,
                  ),
                  if (_exportProgress != null)
                    LinearProgressIndicator(
                      value: _exportProgress == 0 ? null : _exportProgress,
                    ),
                ],
              ),
              const SizedBox(height: 16),
              _buildSectionCard(
                isDark,
                'Legal & Policies',
                Symbols.policy_rounded,
                [
                  _buildTapRow(
                    isDark,
                    icon: Symbols.description_rounded,
                    title: 'Terms of Service',
                    subtitle: 'Read our terms of service',
                    onTap: () => _launchUrl(AppConstants.termsUrl),
                  ),
                  _buildTapRow(
                    isDark,
                    icon: Symbols.privacy_tip_rounded,
                    title: 'Privacy Policy',
                    subtitle: 'Read our privacy policy',
                    onTap: () => _launchUrl(AppConstants.privacyUrl),
                  ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}
