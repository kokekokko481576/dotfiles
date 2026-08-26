-- ~/.config/nvim/after/ftplugin/typst.lua

local opts = { noremap = true, silent = true, buffer = true }

-- tinymist (Typst LSP) がインストールされていれば有効化する
-- (mason/lspconfig 経由の共通セットアップはこの環境では未整備のため、ここで直接起動する)
if vim.fn.executable("tinymist") == 1 then
  vim.lsp.start({
    name = "tinymist",
    cmd = { "tinymist" },
    root_dir = vim.fs.dirname(vim.fs.find({ ".git" }, { upward = true })[1]) or vim.fn.expand("%:p:h"),
  })
end

-- <leader>lc / <leader>lk で typst-preview.nvim のプレビューを開始/停止する
-- (LaTeX 環境の <leader>lc / <leader>lk と同じキーマップに揃えてある)
vim.keymap.set("n", "<leader>lc", "<cmd>TypstPreview<CR>", opts)
vim.keymap.set("n", "<leader>lk", "<cmd>TypstPreviewStop<CR>", opts)
