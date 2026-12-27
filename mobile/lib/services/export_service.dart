import 'dart:convert';
import 'dart:io';
import 'package:archive/archive_io.dart';
import 'package:dio/dio.dart';
import 'package:path/path.dart' as p;

/// A finished export.
class DataExport {
  const DataExport({required this.file, required this.missingFiles});

  /// The ZIP file, in the app's temporary folder.
  final File file;

  /// How many photos or PDFs no longer exist on the server.
  final int missingFiles;
}

/// Puts everything stored about the user in one ZIP file.
class ExportService {
  ExportService({
    required this.fetchExport,
    required this.temporaryDirectory,
    Dio? dio,
  }) : _dio =
           dio ??
           Dio(
             BaseOptions(
               connectTimeout: const Duration(seconds: 30),
               receiveTimeout: const Duration(seconds: 60),
             ),
           );

  /// Gets the user's data, and links to their files, from the server.
  final Future<Map<String, dynamic>> Function() fetchExport;
  final Future<Directory> Function() temporaryDirectory;

  // The links are already signed, so they must not get the user's token.
  final Dio _dio;

  /// Creates the ZIP file. [onProgress] gets a value from 0 to 1.
  ///
  /// Throws if anything but a missing file goes wrong, so that an incomplete
  /// export is never mistaken for a complete one.
  Future<DataExport> create({void Function(double)? onProgress}) async {
    final directory = Directory(
      p.join((await temporaryDirectory()).path, 'data_export'),
    );
    if (await directory.exists()) await directory.delete(recursive: true);
    await directory.create(recursive: true);

    try {
      final export = await fetchExport();
      final files = (export['files'] as List).cast<Map<String, dynamic>>();
      final day = DateTime.now().toIso8601String().substring(0, 10);
      final zip = File(p.join(directory.path, 'reclaima-data-$day.zip'));
      final missing = <String>[];

      final encoder = ZipFileEncoder()..create(zip.path);
      try {
        for (final (index, file) in files.indexed) {
          final path = file['path'] as String;
          final download = File(p.join(directory.path, 'download'));
          if (await _download(file['url'] as String, download)) {
            await encoder.addFile(download, path);
            await download.delete();
          } else {
            missing.add(path);
          }
          onProgress?.call((index + 1) / files.length);
        }

        final data = {
          ...export['data'] as Map<String, dynamic>,
          if (missing.isNotEmpty) 'missing_files': missing,
        };
        encoder.addArchiveFile(
          ArchiveFile.bytes(
            'data.json',
            utf8.encode(const JsonEncoder.withIndent('  ').convert(data)),
          ),
        );
      } finally {
        await encoder.close();
      }
      return DataExport(file: zip, missingFiles: missing.length);
    } catch (_) {
      await directory.delete(recursive: true);
      rethrow;
    }
  }

  /// Returns false if the file doesn't exist on the server.
  Future<bool> _download(String url, File target) async {
    for (var attempt = 1; ; attempt++) {
      try {
        await _dio.download(url, target.path);
        return true;
      } on DioException catch (e) {
        final status = e.response?.statusCode;
        if (status == 404) return false;
        if (attempt == 3 || (status != null && status < 500)) rethrow;
        await Future<void>.delayed(Duration(seconds: attempt));
      }
    }
  }
}
