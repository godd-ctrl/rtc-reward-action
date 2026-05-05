# RTC Pull Request Reward GitHub Action

Reusable GitHub Action that rewards contributors with RustChain RTC when a pull request is merged.

## Features

- Configurable RTC amount per merged PR
- Reads contributor wallet from the PR body
- Falls back to a `.rtc-wallet` file in the PR head branch
- Posts a PR comment confirming payment or dry-run payment intent
- Supports dry-run mode for testing
- Uses RustChain signed transfer endpoint: `POST /wallet/transfer/signed`
- Idempotent: skips if this action already posted a reward comment

## Marketplace Usage

```yaml
name: RTC reward

on:
  pull_request:
    types: [closed]

jobs:
  reward:
    if: github.event.pull_request.merged == true
    runs-on: ubuntu-latest
    permissions:
      contents: read
      pull-requests: write
    steps:
      - uses: godd-ctrl/rtc-reward-action@v1
        with:
          github-token: ${{ secrets.GITHUB_TOKEN }}
          node-url: https://rustchain.org
          amount: 5
          wallet-from: project-fund
          admin-private-key: ${{ secrets.RTC_ADMIN_PRIVATE_KEY }}
          dry-run: "false"
```

## Contributor Wallet Discovery

The action first searches the PR body for:

```text
Wallet: RTC123...
RTC Wallet: contributor-wallet-name
```

If no wallet is found, it reads `.rtc-wallet` from the contributor's branch.

## Dry Run

Dry run mode is the default and posts the comment without submitting a transfer:

```yaml
- uses: godd-ctrl/rtc-reward-action@v1
  with:
    github-token: ${{ secrets.GITHUB_TOKEN }}
    amount: 5
    wallet-from: project-fund
    dry-run: "true"
```

## Inputs

| Input | Required | Default | Description |
| --- | --- | --- | --- |
| `github-token` | yes | `${{ github.token }}` | Token for PR comments and wallet file lookup |
| `node-url` | yes | `https://rustchain.org` | RustChain node URL |
| `amount` | yes | `5` | RTC amount to award |
| `wallet-from` | yes | | Funding wallet/miner ID |
| `admin-private-key` | no | | Hex Ed25519 private key/seed for live signed transfer |
| `fee` | no | `1000` | Transfer fee in smallest units |
| `dry-run` | no | `true` | If true, no transfer is submitted |
| `wallet-file` | no | `.rtc-wallet` | Fallback wallet file path |

## Security

- Never hard-code the admin private key.
- Store `RTC_ADMIN_PRIVATE_KEY` as a GitHub Actions secret.
- Keep `dry-run: "true"` until the workflow has been verified.
- The action does not ask for user private keys or seed phrases.

## Release / Marketplace Publishing

1. Push this repo publicly with `action.yml` at the repository root.
2. Create a semver tag:

```bash
git tag v1
git push origin v1
```

3. Draft a GitHub release from the `v1` tag.
4. GitHub will detect `action.yml` and offer Marketplace publishing metadata.
