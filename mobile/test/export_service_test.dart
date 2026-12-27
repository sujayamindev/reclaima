import 'dart:convert';
import 'dart:io';
import 'package:archive/archive.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/services/export_service.dart';

void main() {
  late HttpServer server;
  late Directory directory;
  late Map<String, int> requests;

  setUp(() async {
    requests = {};
    directory = await Directory.systemTemp.createTemp();
    server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    server.listen((request) async {
      final path = request.uri.path;
      final count = requests.update(path, (n) => n + 1, ifAbsent: () => 1);
      expect(request.headers.value('authorization'), isNull);
      if (path == '/missing') request.response.statusCode = 404;
      if (path == '/forbidden') request.response.statusCode = 403;
      if (path == '/flaky' && count == 1) request.response.statusCode = 503;
      request.response.write('content of $path');
      await request.response.close();
    });
  });

  tearDown(() async {
    await server.close(force: true);
    await directory.delete(recursive: true);
  });

  ExportService service(List<String> names) => ExportService(
    temporaryDirectory: () async => directory,
    fetchExport: () async => {
      'data': {
        'profile': {'display_name': 'නිමල්'},
      },
      'files': [
        for (final name in names)
          {
            'path': 'files/සතොස/$name.jpg',
            'url': 'http://127.0.0.1:${server.port}/$name',
          },
      ],
    },
  );

  Archive read(DataExport export) =>
      ZipDecoder().decodeBytes(export.file.readAsBytesSync(), verify: true);
  String text(Archive zip, String name) =>
      utf8.decode(zip.findFile(name)!.readBytes()!);

  test('puts the data and every file in the ZIP', () async {
    final progress = <double>[];
    final export = await service([
      'front',
      'flaky',
    ]).create(onProgress: progress.add);

    final zip = read(export);
    expect(zip.files.map((f) => f.name), [
      'files/සතොස/front.jpg',
      'files/සතොස/flaky.jpg',
      'data.json',
    ]);
    expect(text(zip, 'files/සතොස/front.jpg'), 'content of /front');
    // A brief server problem is retried.
    expect(text(zip, 'files/සතොස/flaky.jpg'), 'content of /flaky');
    final data = jsonDecode(text(zip, 'data.json')) as Map<String, dynamic>;
    expect(data['profile'], {'display_name': 'නිමල්'});
    expect(data.containsKey('missing_files'), isFalse);
    expect(progress, [0.5, 1.0]);
    expect(export.missingFiles, 0);
  });

  test('says which files are missing', () async {
    final export = await service(['missing', 'front']).create();

    expect(export.missingFiles, 1);
    final data = jsonDecode(text(read(export), 'data.json'));
    expect(data['missing_files'], ['files/සතොස/missing.jpg']);
  });

  test('fails and leaves nothing behind if a file cannot be read', () async {
    await expectLater(
      service(['front', 'forbidden']).create(),
      throwsA(isA<Exception>()),
    );
    expect(directory.listSync(), isEmpty);
  });

  test('works without files, and replaces the previous export', () async {
    await service(['front']).create();
    final export = await service([]).create();

    expect(read(export).files.map((f) => f.name), ['data.json']);
    expect(export.file.parent.listSync(), hasLength(1));
  });
}
