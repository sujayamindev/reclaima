import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/data/models/notification_preferences_model.dart';
import 'package:mobile/providers/service_providers.dart';
import 'package:mobile/screens/settings/subscreens/notification_settings_screen.dart';
import 'package:mobile/services/notification_service.dart';

/// Keeps the preferences in memory, like the server.
class _FakeService extends Fake implements NotificationService {
  NotificationPreferencesModel stored = const NotificationPreferencesModel(
    id: 'p',
    userId: 'u',
    warrantyLeadDays: 60,
  );
  bool offline = false;

  @override
  Future<NotificationPreferencesModel?> getPreferences() async {
    await Future<void>.delayed(const Duration(milliseconds: 50));
    return stored;
  }

  @override
  Future<NotificationPreferencesModel> savePreferences(
    NotificationPreferencesModel prefs,
  ) async {
    if (offline) throw Exception('offline');
    return stored = prefs;
  }
}

void main() {
  late _FakeService service;
  setUp(() => service = _FakeService());

  Future<void> openScreen(WidgetTester tester) async {
    tester.view.physicalSize = const Size(1200, 3000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    // A new key each time, so nothing survives from the previous visit.
    await tester.pumpWidget(
      ProviderScope(
        key: UniqueKey(),
        overrides: [notificationServiceProvider.overrideWithValue(service)],
        child: const MaterialApp(home: NotificationSettingsScreen()),
      ),
    );
    await tester.pumpAndSettle();
  }

  // The last switch on the screen.
  final quietHours = find.byType(Switch).last;
  bool isOn(WidgetTester tester) => tester.widget<Switch>(quietHours).value;

  testWidgets('quiet hours are still on or off after reopening', (
    tester,
  ) async {
    await openScreen(tester);
    expect(isOn(tester), isFalse);

    await tester.tap(quietHours);
    await tester.pumpAndSettle();
    await openScreen(tester);
    expect(isOn(tester), isTrue);
    expect(service.stored.quietHoursStart, 22);
    // Saving must not reset the other settings to their defaults.
    expect(service.stored.warrantyLeadDays, 60);

    await tester.tap(quietHours);
    await tester.pumpAndSettle();
    await openScreen(tester);
    expect(isOn(tester), isFalse);
    expect(service.stored.quietHoursStart, isNull);
  });

  testWidgets('a change that could not be saved is undone', (tester) async {
    await openScreen(tester);
    service.offline = true;
    await tester.tap(quietHours);
    await tester.pump();
    await tester.pump();
    expect(isOn(tester), isFalse);
    expect(find.text('Failed to save preferences'), findsOneWidget);
    await tester.pumpAndSettle(const Duration(seconds: 10));
  });
}
