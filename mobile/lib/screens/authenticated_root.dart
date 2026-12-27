// coverage:ignore-file
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../core/utils/logger.dart';
import '../providers/service_providers.dart';
import 'main_shell.dart';

/// Wraps [MainShell] and initialises [NotificationService] once the widget
/// tree is bound and the user is authenticated.
class AuthenticatedRoot extends ConsumerStatefulWidget {
  const AuthenticatedRoot({super.key});

  @override
  ConsumerState<AuthenticatedRoot> createState() => _AuthenticatedRootState();
}

class _AuthenticatedRootState extends ConsumerState<AuthenticatedRoot> {
  bool _notifInitialised = false;

  @override
  void initState() {
    super.initState();
    // Defer to post-frame so navigatorKey.currentContext is bound
    WidgetsBinding.instance.addPostFrameCallback((_) => _initNotifications());
  }

  Future<void> _initNotifications() async {
    if (_notifInitialised) return;
    _notifInitialised = true;
    try {
      await ref.read(notificationServiceProvider).init();
    } catch (e) {
      logger.e('Notification init error: $e');
    }
  }

  @override
  Widget build(BuildContext context) => const MainShell();
}
