import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/data/models/receipt_line_item_model.dart';
import 'package:mobile/data/models/receipt_model.dart';
import 'package:mobile/data/repositories/receipt_repository.dart';
import 'package:mobile/providers/receipt_provider.dart';
import 'package:mobile/providers/service_providers.dart';
import 'package:mobile/screens/receipt/receipt_confirmation_screen.dart';

class _FakeRepository extends Fake implements ReceiptRepository {
  final created = <Map<String, dynamic>>[];
  final calls = <String>[];
  String? failOn;

  @override
  Future<ReceiptModel> createReceipt(Map<String, dynamic> data) async {
    created.add(data);
    throw Exception('offline');
  }

  ReceiptLineItemModel _save(String call, String id) {
    if (call == failOn) throw Exception('offline');
    calls.add(call);
    final now = DateTime(2026);
    return ReceiptLineItemModel(
      id: id,
      receiptId: 'r',
      rowIndex: 0,
      createdAt: now,
      updatedAt: now,
    );
  }

  @override
  Future<ReceiptLineItemModel> createLineItem(
    String receiptId,
    Map<String, dynamic> data,
  ) async => _save('create ${data['productName']}', 'new');

  @override
  Future<ReceiptLineItemModel> updateLineItem(
    String receiptId,
    String itemId,
    Map<String, dynamic> data,
  ) async => _save('update $itemId', itemId);

  @override
  Future<List<ReceiptModel>> syncReceipts() async {
    calls.add('sync');
    throw Exception('offline');
  }
}

void main() {
  late _FakeRepository repository;
  setUp(() => repository = _FakeRepository());

  testWidgets('a new receipt is sent together with all its items', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(1200, 6000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [receiptRepositoryProvider.overrideWithValue(repository)],
        child: MaterialApp(
          home: ReceiptConfirmationScreen(
            receiptId: null,
            isManualEntry: true,
            formData: const {'storeName': 'Shop', 'purchaseDate': '2026-05-01'},
            itemsPayload: [
              for (var i = 0; i < 30; i++)
                {'productName': 'Item $i', 'warrantyPeriodMonths': null},
            ],
          ),
        ),
      ),
    );
    await tester.pump();

    await tester.tap(find.byType(ElevatedButton).last);
    await tester.pump();
    await tester.pump();

    final sent = repository.created.single;
    expect(sent['storeName'], 'Shop');
    expect(sent['lineItems'], [
      for (var i = 0; i < 30; i++) {'productName': 'Item $i'},
    ]);
    expect(find.textContaining('Failed to save'), findsOneWidget);
    await tester.pumpAndSettle(const Duration(seconds: 10));
  });

  group('saving the items of an existing receipt', () {
    Future<String?> save() {
      final container = ProviderContainer(
        overrides: [receiptRepositoryProvider.overrideWithValue(repository)],
      );
      addTearDown(container.dispose);
      container.listen(receiptControllerProvider, (_, _) {});
      return container.read(receiptControllerProvider.notifier).saveLineItems(
        'r',
        [
          ('a', {'productName': 'A'}),
          ('b', {'productName': 'B'}),
          (null, {'productName': 'C'}),
        ],
      );
    }

    test('saves each one, even if refreshing the list fails', () async {
      expect(await save(), 'a');
      expect(repository.calls, ['update a', 'update b', 'create C', 'sync']);
    });

    test('stops and reports it if one fails', () async {
      repository.failOn = 'update b';
      expect(await save(), isNull);
      expect(repository.calls, ['update a', 'sync']);
    });
  });
}
