# Публикация 0.3.0-beta.1

Ветка [release/v0.3.0-beta.1](https://github.com/asgdev-prog/procurement-analytics/tree/release/v0.3.0-beta.1) содержит проверенный срез разработки и документацию к нему. Исходный публичный коммит прошёл workflow Tests. [Первый прогон CI](https://github.com/asgdev-prog/procurement-analytics/actions/runs/49125035056) · [Результаты проверок](../RELEASE_REPORT.md)

## Pull Request

1. Откройте сравнение с `main` и проверьте **Files changed**. [Создать Pull Request](https://github.com/asgdev-prog/procurement-analytics/compare/main...release/v0.3.0-beta.1?expand=1)
2. В описании укажите версию и добавьте ссылку на отчёт о проверках. Создайте черновик, если ревью ещё не завершено.
3. Проверьте успешное завершение **Tests / pytest** для последнего коммита ветки и проверки, запущенные для PR. [Запуски релизной ветки](https://github.com/asgdev-prog/procurement-analytics/actions/workflows/tests.yml?query=branch%3Arelease%2Fv0.3.0-beta.1)

## После ревью и согласования выпуска

1. Слейте одобренный PR в `main` и возьмите SHA итогового коммита из карточки PR.
2. Создайте тег `v0.3.0-beta.1` на этом коммите. В **Releases → Draft a new release** выберите тег и отметьте выпуск как **pre-release**.
3. Добавьте описание по отчёту о проверках и приложите файлы поставки. Перед публикацией сверьте вложения с `SHA256SUMS.txt`. [Релизы на GitHub](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)

| Вложение | Содержимое |
|---|---|
| `procurement-analytics-0.3.0-beta.1.zip` | Исходники, документация и тесты |
| `procurement-analytics-bi-0.3.0-beta.1.zip` | Переносимый PBIP, PBIX, снимки и CSV |
| `procurement-analytics-0.3.0-beta.1.pbix` | Отчёт со встроенным синтетическим demo |
| `SHA256SUMS.txt` | Контрольные суммы трёх файлов |
