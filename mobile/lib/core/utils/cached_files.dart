// coverage:ignore-file
import 'dart:io';
import 'package:cached_network_image/cached_network_image.dart';
import 'package:flutter/painting.dart';
import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';

const _scanExtensions = {
  '.jpg',
  '.jpeg',
  '.png',
  '.webp',
  '.heic',
  '.pdf',
  '.zip',
};

/// Delete the images, scans, claim PDFs and data exports the app keeps for itself.
///
/// Files the user saved to their Downloads folder are left alone.
Future<void> clearCachedFiles() async {
  PaintingBinding.instance.imageCache.clear();
  await CachedNetworkImageProvider.defaultCacheManager.emptyCache();

  final documents = await getApplicationDocumentsDirectory();
  final claimPdfs = Directory(p.join(documents.path, 'claim_pdfs'));
  if (await claimPdfs.exists()) await claimPdfs.delete(recursive: true);

  // Copies made by the camera, file picker and image compressor.
  final temporary = await getTemporaryDirectory();
  await for (final file in temporary.list(recursive: true)) {
    if (file is File &&
        _scanExtensions.contains(p.extension(file.path).toLowerCase())) {
      await file.delete();
    }
  }
}
