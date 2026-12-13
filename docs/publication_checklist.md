# Подготовка к публикации

Проект, данные и тема отчёта созданы для синтетической демонстрации. Поставка включает собственные определения PBIR/TMDL, DAX, M, PNG проекта и JSON-темы. Visuals используют стандартные типы Desktop. Дистрибутивы Desktop и PostgreSQL, отдельные библиотеки Microsoft и кеши исключены из поставки. Решение о лицензии репозитория принимает владелец. [Power BI Projects](https://learn.microsoft.com/en-us/power-bi/developer/projects/projects-overview) · [Темы Desktop](https://learn.microsoft.com/en-us/power-bi/create-reports/desktop-report-themes)

## Локальная ветка

Публикационная ветка `codex/procurement-demo` подготовлена от `origin/main`. В индекс помещён результат `git merge --squash codex/procurement-beta1`. Ранний локальный путь, шаблон отчёта и адреса авторов из предыдущих коммитов остаются в истории разработки.

Перед первым публичным коммитом получите точный адрес GitHub noreply в настройках своего аккаунта или выберите подтверждённую почту, которую готовы раскрыть. Параметр `git -c` действует только для этой команды. [Настройка адреса коммитов](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address)

```powershell
git status --short --branch
git fetch origin main
git rev-parse HEAD origin/main
git diff --cached --check
git diff --cached --stat
$publicationEmail = Read-Host 'Подтверждённый адрес GitHub для публичного коммита'
git -c "user.email=$publicationEmail" commit -m "Prepare Procurement Analytics System 0.3.0-beta.1 for review"
git log -1 --format=fuller
```

Два хеша `HEAD` и `origin/main` перед коммитом должны совпадать. Если main успел измениться, сначала обновите локальный squash на новом основании и повторите проверку diff. Поле `Committer` в `git log` проверяется вместе с полем `Author`.

## Публикация через GitHub CLI

Следующие шаги выполняются после разрешения владельца. `gh auth status` проверяет аккаунт и доступ. [GitHub CLI](https://cli.github.com/manual/gh_auth_status)

```powershell
gh --version
gh auth status --hostname github.com
git push -u origin codex/procurement-demo
gh pr create --draft --base main --head codex/procurement-demo --title "Procurement Analytics System 0.3.0-beta.1" --body "Результаты проверки и воспроизведение приведены в RELEASE_REPORT.md."
gh pr checks codex/procurement-demo --watch
```

После успешных проверок и ревью переведите PR в статус Ready for review и выполните squash merge. Сохраните локальный checkout с артефактами.

```powershell
gh pr ready codex/procurement-demo
gh pr merge codex/procurement-demo --squash
gh pr view codex/procurement-demo --json state,mergeCommit
git fetch origin main
```

После подтверждения слияния укажите SHA `mergeCommit.oid` из результата команды. Тег ставится на этот коммит в main, чтобы последующие изменения main не попали в beta. [Справка gh pr merge](https://cli.github.com/manual/gh_pr_merge)

```powershell
$releaseCommit = gh pr view codex/procurement-demo --json mergeCommit --jq '.mergeCommit.oid'
if (-not $releaseCommit) { throw 'Merge commit is required' }
git merge-base --is-ancestor $releaseCommit origin/main
if ($LASTEXITCODE -ne 0) { throw 'Release commit must be in origin/main' }
git tag -a v0.3.0-beta.1 $releaseCommit -m "Procurement Analytics System 0.3.0-beta.1"
git push origin refs/tags/v0.3.0-beta.1
gh release create v0.3.0-beta.1 --verify-tag --draft --prerelease --title "Procurement Analytics System 0.3.0-beta.1" --notes-file RELEASE_REPORT.md artifacts/procurement-analytics-0.3.0-beta.1.pbix artifacts/procurement-analytics-0.3.0-beta.1.zip artifacts/procurement-analytics-bi-0.3.0-beta.1.zip artifacts/SHA256SUMS.txt
gh release view v0.3.0-beta.1 --json isDraft,isPrerelease,assets
```

Сверьте имена и размеры вложений, затем опубликуйте проверенный черновик. [Справка gh release create](https://cli.github.com/manual/gh_release_create)

```powershell
gh release edit v0.3.0-beta.1 --draft=false
```

## Публикация через веб-интерфейс

1. После локального коммита и разрешения владельца выполните `git push -u origin codex/procurement-demo` обычным Git с настроенной авторизацией.
2. В репозитории откройте **Pull requests → New pull request**, выберите base `main` и compare `codex/procurement-demo`, проверьте **Files changed** и создайте draft PR. [Создание pull request](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/proposing-changes-to-your-work-with-pull-requests/creating-a-pull-request)
3. Проверьте статус **Checks** в PR и журнал **Actions → Tests → pytest**. После зелёных проверок и ревью выберите **Ready for review → Squash and merge**.
4. Создайте и отправьте тег командами `git tag -a` и `git push origin refs/tags/v0.3.0-beta.1` выше. Возьмите SHA итогового коммита из карточки merged PR вместо команды `gh pr view`.
5. Откройте **Releases → Draft a new release**, выберите существующий тег `v0.3.0-beta.1`, добавьте описание из `RELEASE_REPORT.md`, отметьте **This is a pre-release** и приложите PBIX, оба ZIP и `SHA256SUMS.txt`. Проверьте вложения в черновике перед **Publish release**. [Релизы на GitHub](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)
