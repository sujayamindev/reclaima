import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/data/database/app_database.dart';

void main() {
  test('clearAll removes every row from every table', () async {
    final db = AppDatabase.forTesting();
    addTearDown(db.close);
    final now = DateTime(2026);

    await db.upsertReceipt(
      ReceiptsCompanion.insert(
        id: 'r',
        userId: 'u',
        status: 'COMPLETED',
        createdAt: now,
        updatedAt: now,
      ),
    );
    await db
        .into(db.receiptLineItems)
        .insert(
          ReceiptLineItemsCompanion.insert(
            id: 'i',
            receiptId: 'r',
            createdAt: now,
            updatedAt: now,
          ),
        );
    await db.addToUploadQueue(
      UploadQueueCompanion.insert(
        id: 'q',
        receiptId: 'r',
        localImagePath: 'scan.jpg',
        createdAt: now,
      ),
    );
    await db.upsertClaimWithImages(
      ClaimDocumentsCompanion.insert(
        id: 'c',
        receiptId: 'r',
        lineItemId: 'i',
        issueDescription: 'Broken',
        createdAt: now,
        updatedAt: now,
      ),
      [
        ClaimDefectImagesCompanion.insert(
          id: 'd',
          claimId: 'c',
          s3ObjectKey: 'k',
          createdAt: now,
        ),
      ],
    );

    Future<List<int>> rowCounts() async => [
      for (final table in db.allTables) (await db.select(table).get()).length,
    ];
    expect(await rowCounts(), everyElement(1));

    await db.clearAll();
    expect(await rowCounts(), everyElement(0));
  });
}
