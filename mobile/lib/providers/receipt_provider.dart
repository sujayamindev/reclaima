// coverage:ignore-file
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:riverpod_annotation/riverpod_annotation.dart';
import '../core/utils/logger.dart';
import '../data/models/receipt_model.dart';
import '../data/models/receipt_line_item_model.dart';
import 'auth_provider.dart';
import 'service_providers.dart';

part 'receipt_provider.g.dart';

/// Receipts list provider
final receiptsProvider = FutureProvider<List<ReceiptModel>>((ref) async {
  // Gate on Firebase auth (cached locally) rather than the backend profile fetch,
  // so the local SQLite cache is still readable when the device is offline.
  final firebaseUser = ref.watch(currentUserProvider);
  if (firebaseUser == null) return [];

  final repository = ref.watch(receiptRepositoryProvider);
  return await repository.getReceipts(forceRefresh: true);
});

/// Single receipt provider
final receiptProvider = FutureProvider.family<ReceiptModel, String>((
  ref,
  id,
) async {
  final receiptService = ref.watch(receiptServiceProvider);
  return await receiptService.getReceipt(id);
});

/// Pre-signed S3 URL provider
final receiptImageUrlProvider = FutureProvider.family<String?, String>((
  ref,
  receiptId,
) async {
  final receiptService = ref.watch(receiptServiceProvider);
  return await receiptService.getReceiptImageUrl(receiptId);
});

/// Receipt Controller
@riverpod
class ReceiptController extends AsyncNotifier<void> {
  @override
  Future<void> build() async {}

  /// Refreshes the copy on the phone. A failure here must not look like a failed
  /// save, or the user would save the same thing again.
  Future<void> _syncAfterSave() async {
    try {
      await ref.read(receiptRepositoryProvider).syncReceipts();
    } catch (e) {
      logger.w('Could not refresh receipts after saving: $e');
    }
  }

  /// Create a new receipt
  Future<ReceiptModel?> createReceipt(Map<String, dynamic> data) async {
    state = const AsyncValue.loading();
    try {
      final receipt = await ref
          .read(receiptRepositoryProvider)
          .createReceipt(data);
      await _syncAfterSave();
      state = const AsyncValue.data(null);
      return receipt;
    } catch (e, st) {
      state = AsyncValue.error(e, st);
      return null;
    }
  }

  /// Update receipt
  Future<ReceiptModel?> updateReceipt(
    String id,
    Map<String, dynamic> data,
  ) async {
    state = const AsyncValue.loading();
    try {
      final receipt = await ref
          .read(receiptRepositoryProvider)
          .updateReceipt(id, data);
      await _syncAfterSave();
      state = const AsyncValue.data(null);
      return receipt;
    } catch (e, st) {
      state = AsyncValue.error(e, st);
      return null;
    }
  }

  /// Delete receipt
  Future<bool> deleteReceipt(String id) async {
    state = const AsyncValue.loading();
    try {
      await ref.read(receiptRepositoryProvider).deleteReceipt(id);
      await ref.read(receiptRepositoryProvider).syncReceipts();
      ref.invalidate(receiptsProvider);
      ref.invalidate(receiptProvider(id));
      state = const AsyncValue.data(null);
      return true;
    } catch (e, st) {
      state = AsyncValue.error(e, st);
      return false;
    }
  }

  /// Delete a single line item
  Future<bool> deleteLineItem(String receiptId, String itemId) async {
    state = const AsyncValue.loading();
    try {
      await ref
          .read(receiptRepositoryProvider)
          .deleteLineItem(receiptId, itemId);
      await ref.read(receiptRepositoryProvider).syncReceipts();
      ref.invalidate(receiptsProvider);
      ref.invalidate(receiptProvider(receiptId));
      state = const AsyncValue.data(null);
      return true;
    } catch (e, st) {
      state = AsyncValue.error(e, st);
      return false;
    }
  }

  /// Upload receipt file
  Future<ReceiptModel?> uploadReceipt(String receiptId, String filePath) async {
    state = const AsyncValue.loading();
    try {
      final receipt = await ref
          .read(receiptRepositoryProvider)
          .uploadReceipt(receiptId, filePath);
      await ref.read(receiptRepositoryProvider).syncReceipts();
      state = const AsyncValue.data(null);
      return receipt;
    } catch (e, st) {
      state = AsyncValue.error(e, st);
      return null;
    }
  }

  /// Update a single line item
  Future<ReceiptLineItemModel?> updateLineItem(
    String receiptId,
    String itemId,
    Map<String, dynamic> data,
  ) async {
    state = const AsyncValue.loading();
    try {
      final lineItem = await ref
          .read(receiptRepositoryProvider)
          .updateLineItem(receiptId, itemId, data);
      await ref.read(receiptRepositoryProvider).syncReceipts();
      state = const AsyncValue.data(null);
      return lineItem;
    } catch (e, st) {
      state = AsyncValue.error(e, st);
      return null;
    }
  }

  /// Saves the items of an existing receipt, one after the other.
  ///
  /// Each entry has the item's ID, or null for a new item, and its data. Returns
  /// the ID of the first item, or null if an item could not be saved. It stops
  /// there, so trying again never adds an item twice.
  Future<String?> saveLineItems(
    String receiptId,
    List<(String?, Map<String, dynamic>)> items,
  ) async {
    state = const AsyncValue.loading();
    final repository = ref.read(receiptRepositoryProvider);
    String? firstId;
    try {
      for (final (id, data) in items) {
        final saved = id == null
            ? await repository.createLineItem(receiptId, data)
            : await repository.updateLineItem(receiptId, id, data);
        firstId ??= saved.id;
      }
      state = const AsyncValue.data(null);
      return firstId;
    } catch (e, st) {
      state = AsyncValue.error(e, st);
      return null;
    } finally {
      await _syncAfterSave();
    }
  }

  /// Extract OCR
  Future<Map<String, dynamic>?> extractOcr(
    String? frontImagePath,
    String? backImagePath, {
    String? pdfPath,
  }) async {
    state = const AsyncValue.loading();
    try {
      final result = await ref
          .read(receiptRepositoryProvider)
          .extractOcr(frontImagePath, backImagePath, pdfPath: pdfPath);
      state = const AsyncValue.data(null);
      return result;
    } catch (e, st) {
      state = AsyncValue.error(e, st);
      return null;
    }
  }
}
