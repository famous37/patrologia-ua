# Патрологія — Bibliotheca Patrum

Централізована українська цифрова бібліотека святоотцівської спадщини. Стартовий пакет: імпорт архіву «Нашої Парафії», локальний офлайн-читач, JSON, SQLite та редакційний реєстр. Самі тексти в репозиторій не включено.

## Початок роботи

Python 3.10+, Termux / Linux / macOS.

```sh
pip install requests beautifulsoup4
python tools/parafia_library.py --output ../Parafia_Library
python tools/build.py ../Parafia_Library
```

Відкрийте `private/reader/index.html` у браузері. `library.json` — структуровані тексти, `library.sqlite3` — база для застосунків, `review.csv` — редакційний реєстр. За замовчуванням імпортується розділ святоотцівських творів; `--all-library` додає інші розділи.

## Каталогізація і права

`catalog/sources.json` — джерела. `catalog/metadata.json` та `catalog/rights.json` — словники, ключем є точний кінцевий URL. Метадані: title, author, work, century, translator, edition, kind, attribution. Типи: work, chapter, volume, index, unclassified. Атрибуція: authentic, disputed, pseudonymous, unreviewed. Права: status (public_domain, licensed, permission, unreviewed), evidence, license.

```sh
python tools/build.py ../Parafia_Library --public
```

Публічний експорт дозволено тільки для записів із визначеними автором і типом твору та документованою підставою публікації. Перед публікацією перевірити атрибуцію, примітки, біблійні цитати, повноту й умови ліцензії. Не публікувати вихідний архів чи private/.

## Розвиток

- Імпорт корпусів Тертуліана, Іполита, апологетів та апостольських мужів.
- Каталогізація, редакційна перевірка та бібліографія.
- EPUB/PDF, біблійний покажчик, Android та браузерна бібліотека.

Код та тексти мають окремі умови використання. Репозиторій не надає прав на сторонні переклади.
