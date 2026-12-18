# Сценарий защиты

## Стенд защиты

Запустите из корня проекта.

```bash
make defense
```

Команда запускает [Swagger на порту 8002](http://127.0.0.1:8002/docs) и PostgreSQL с исходным набором из 120 000 просмотров. Swagger, DBeaver и замеры используют одну базу `online_cinema`. Повторный запуск сохраняет данные. Команда `make defense-benchmark` запускает тот же стенд.

Логины и пароли хранятся в локальном `.env.defense-benchmark-logins`. В Swagger вызовите `POST /auth/login` и вставьте полученный `access_token` в **Authorize**.

- `defense_viewer` — для показа покупки, просмотра и рецензии.
- `defense_rehearsal` — для репетиции. `defense_backup` — запасной зритель.
- `defense_admin` — для цен, отчётов и аудита. Его пароль указан в `ADMIN_PASSWORD`, для всех демонстрационных зрителей используется `VIEWER_PASSWORD`.
- `race_viewer` и `race_retry` — отдельные зрители для опыта с двумя подключениями. Тарифы `Гонка 30` и `Гонка 90` уже созданы командой подготовки.

Для DBeaver возьмите текущий `Host` из строки, которую выводит `make defense`. В ней также указаны порт, имя базы и роль. Пароль роли `cinema_api` находится в `API_DB_PASSWORD` в локальном `.env.defense-benchmark`.

В DBeaver выполните запрос ниже, чтобы посчитать просмотры восьми зрителей нагрузочного набора. Просмотры, добавленные при показе под `defense_viewer` или `defense_rehearsal`, в это число не войдут.

```sql
SELECT count(*) AS benchmark_views
FROM cinema.watch_history AS w
JOIN cinema.users AS u USING (user_id)
WHERE starts_with(u.username, 'bench_viewer_');
```

## Демонстрация API и SQL

1. Открыть Swagger демонстрационного стенда и войти как `defense_viewer`. Показать разграничение прав, вызвав `GET /admin/audit` с его токеном. Ожидается 403.
2. Под зрителем купить подписку, повторить запрос с тем же UUID и показать прежние `subscription_id` и `payment_id`. Затем продлить её с новым UUID. В истории показать соседние периоды и подтверждённые суммы.
3. Начать просмотр, сохранить часть прогресса, завершить с рецензией и показать историю. Повторное создание рецензии возвращает 409. Попытка сохранить прогресс выше длительности возвращает 422.
4. Под администратором изменить цену, повторно прочитать историю оплат и показать, что оплата фиксируется в момент покупки. Показать просмотр действующей цены и цены на заданную дату по `GET /plans/{plan_id}?as_of=...`.
5. Открыть `GET /admin/reports/genre-monthly` и `GET /admin/reports/genre-snapshot` за период нового просмотра. Для декабря задать `start=2026-12-01` и `end=2027-01-01`. Запустить `make defense-refresh` и повторить запрос витрины. Показать одинаковые метрики для заполненных групп и обновившееся поле `refreshed_at`.
6. Если нужно показать тесты, запустить `make defense-test`. В сценарии отказа записи оплаты откатываются подписка и её аудит. В сценарии ошибки рецензии откатывается обновление прогресса. В тесте миграции сбой после DDL оставляет прежний столбец с ценой и все строки исходной базы.

Доступ к фильму проверяется при начале просмотра. Обновление прогресса принадлежит уже начатой сессии. Прогресс монотонный, повторный просмотр создаёт отдельную работу с фильмом. При обсуждении длительности покажите сохранённый `duration_at_start` и значение `movies.duration_minutes` после правки каталога.

## Два независимых подключения

Откройте два терминала в корне проекта. В каждом подключитесь к демонстрационному стенду. PostgreSQL использует `READ COMMITTED`.

```bash
make defense-psql
```

### Аномалия проверки перед записью

Первое подключение создаёт учебную таблицу. В бизнес-таблицы эта часть опыта ничего не записывает. Значение `user_id = 1` здесь обозначает условного зрителя.

```sql
CREATE SCHEMA IF NOT EXISTS race_demo;
CREATE TABLE IF NOT EXISTS race_demo.periods (
    user_id bigint NOT NULL,
    start_date date NOT NULL,
    end_date date NOT NULL,
    UNIQUE (user_id, start_date, end_date)
);
TRUNCATE race_demo.periods;
```

В обоих подключениях выполните команды ниже до вставок. Оба результата пустые.

```sql
BEGIN;
SELECT * FROM race_demo.periods
WHERE user_id = 1
  AND daterange(start_date, end_date) && daterange('2026-11-28', '2027-02-26');
```

В подключении A добавьте период на 30 дней, в B — на 90 дней. Зафиксируйте обе транзакции.

```sql
-- A
INSERT INTO race_demo.periods VALUES (1, '2026-11-28', '2026-12-28');
COMMIT;

-- B
INSERT INTO race_demo.periods VALUES (1, '2026-11-28', '2027-02-26');
COMMIT;
```

`SELECT * FROM race_demo.periods;` покажет две строки. В уникальный ключ входят разные даты окончания, хотя интервалы пересекаются.

### Защищённая покупка

Используйте подготовленного зрителя `race_viewer` и тарифы `Гонка 30` и `Гонка 90`.

1. A начинает транзакцию и выполняет покупку, оставляя транзакцию открытой.

   ```sql
   BEGIN;
   SELECT * FROM cinema.purchase_subscription(
       (SELECT user_id FROM cinema.users WHERE username = 'race_viewer'),
       (SELECT plan_id FROM cinema.subscription_plans WHERE name = 'Гонка 30'),
       gen_random_uuid(), false
   );
   ```

2. B выполняет те же команды с тарифом `Гонка 90`. Вызов ждёт строковую блокировку зрителя. Пока B ждёт, это можно проверить из A.

   ```sql
   SELECT pid, wait_event_type, pg_blocking_pids(pid)
   FROM pg_stat_activity
   WHERE wait_event_type = 'Lock' AND datname = current_database();
   ```

3. A выполняет `COMMIT`. B получает ошибку о пересечении периода. В B выполните `\errverbose`, чтобы увидеть SQLSTATE `P1001`, затем `ROLLBACK`. В API такой конфликт даёт HTTP 409. Запрос ниже вернёт одну подписку с одной оплатой.

   ```sql
   SELECT s.subscription_id, s.start_date, s.end_date, p.payment_id, p.amount
   FROM cinema.subscriptions s
   JOIN cinema.users u USING (user_id)
   JOIN cinema.payments p USING (subscription_id)
   WHERE u.username = 'race_viewer';
   ```

4. Для повторения с обратным порядком либо с `ROLLBACK` вместо первого `COMMIT` используйте `race_retry` в обоих подключениях. Если A откатывается, B покупает подписку успешно. Все три исхода также проверяет автотест.

Граница транзакции проходит вокруг всего запроса функции. API получает результат после транзакции. Исключающее ограничение PostgreSQL дополнительно защищает интервалы при прямой вставке. История цен использует тот же принцип с диапазонами времени. [Документация PostgreSQL 16](https://www.postgresql.org/docs/16/rangetypes.html#RANGETYPES-CONSTRAINT).

## Планы выполнения

Показать [таблицу замеров](performance.md) и сопоставить выборку истории зрителя до и после индекса. Затем открыть [полные планы](benchmark.json) и показать буферы, стоимость индексов при вставке и время обновления витрины.

Если преподаватель попросит повторить замер, завершите запросы в Swagger и DBeaver, затем выполните команду. Замер временно удаляет и восстанавливает индексы внутри откатываемой транзакции.

```bash
make defense-bench > /tmp/cinema-defense-benchmark.json
```
