import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/providers/auth_provider.dart';
import 'package:mobile/screens/auth/signup_screen.dart';

void main() {
  testWidgets('sign-up links to the terms and the privacy policy', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authStateProvider.overrideWith((ref) => Stream.value(null)),
        ],
        child: const MaterialApp(home: SignupScreen()),
      ),
    );
    await tester.pump();

    final notice = find.textContaining('By signing up', findRichText: true);
    expect(notice, findsOneWidget);
    final text = tester.widget<RichText>(notice).text.toPlainText();
    expect(text, contains('Terms of Service'));
    expect(text, contains('Privacy Policy'));
  });
}
