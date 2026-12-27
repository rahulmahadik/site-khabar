import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'look.dart';
import 'manager.dart';
import 'start.dart';
import 'words.dart';
import 'worker.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await loadWords();
  final kept = await Kept.read();
  runApp(SiteKhabar(first: kept == null ? const FirstScreen() : await home(kept.api, manager: kept.manager)));
}

/// The language belongs to the worker, so it is asked again at every start. Without internet or with a slow server the screens still open.
Future<Widget> home(Api api, {required bool manager}) async {
  if (manager) return ManagerHome(api: api);
  var name = '';
  try {
    final me = await api.get('/api/me').timeout(const Duration(seconds: 8), onTimeout: () => throw NotReached());
    language = me['language'] as String;
    name = me['name'] as String;
  } on Refused catch (refused) {
    if (refused.status == 401) {
      await Kept.forget();
      return FirstScreen(message: t('switched_off'));
    }
  } on NotReached {
    // The language of the phone is used until the next start.
  }
  return WorkerHome(api: api, name: name);
}

class SiteKhabar extends StatelessWidget {
  const SiteKhabar({super.key, required this.first});
  final Widget first;

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'Site Khabar',
    debugShowCheckedModeBanner: false,
    theme: look(),
    home: first,
  );
}
