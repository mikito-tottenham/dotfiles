---
title: Codex Computer UseからmacOS版1Passwordへのアクセスを拒否する
date: 2026-12-07
updated: 2026-12-07
agent: Codex (GPT-6)
status: accepted
---

# Codex Computer UseからmacOS版1Passwordへのアクセスを拒否する

1Passwordのアクセシビリティ情報には、表示中のアイテムの認証情報が含まれることがある。操作中に選択中のアイテムが変わると、目的と異なる情報を取得するおそれがある。取得後の伏字だけに頼ると、取得した値がツール出力に出る経路が残る。

Codexの `computer_use.macos.bundle_ids` で、macOSの1Password（`com.1password.1password`）と1Password 7（`com.agilebits.onepassword7`）を `deny` にする。画面取得や操作の前に、Codexのアプリ別アクセス制御で拒否する。認証情報を使う作業には従来の1Password CLI経路を使う。[Codexの設定リファレンス](https://learn.chatgpt.com/docs/config-file/config-reference)

新規のmacOS環境ではchezmoiの初期設定で拒否を入れる。既存環境では、Codex app-serverの `config/batchWrite` で該当キーを更新し、`config/read` に両方の `deny` が出ることを確認する。稼働設定全体の管理は[ADR-0047](0047-seed-codex-config-without-owning-desktop-state.md)に従う。

変更後も設定を読み込む前から起動しているDesktopクライアントは、再起動後に確認する。実機の動作確認には、ロック状態の1Passwordを使う。
