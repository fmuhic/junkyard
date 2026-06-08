local M = {}

M.initialize = function()
  local signs = {
    { name = "DiagnosticSignError", text = "" },
    { name = "DiagnosticSignWarn", text = "" },
    { name = "DiagnosticSignHint", text = "" },
    { name = "DiagnosticSignInfo", text = "" },
  }

  for _, sign in ipairs(signs) do
    vim.fn.sign_define(
      sign.name,
      {
        texthl = sign.name,
        text = sign.text,
        numhl = ""
      }
    )
  end

  local config = {
    virtual_text = false,
    signs = {
      active = signs,
    },
    update_in_insert = true,
    underline = true,
    severity_sort = true,
    float = {
      focusable = false,
      style = "minimal",
      border = "rounded",
      source = "always",
      header = "",
      prefix = "",
    },
  }

  vim.diagnostic.config(config)

  vim.lsp.handlers["textDocument/hover"] = function(err, result, ctx, config)
    vim.lsp.handlers.hover(err, result, ctx, vim.tbl_extend("force", config or {}, { border = "rounded" }))
  end

  vim.lsp.handlers["textDocument/signatureHelp"] = function(err, result, ctx, config)
    vim.lsp.handlers.signature_help(err, result, ctx, vim.tbl_extend("force", config or {}, { border = "rounded" }))
  end
end

local on_attach_handler = function(client, _)
  if client.name == "tsserver" then
    client.server_capabilities.documentFormattingProvider = false
  end
end

local capabilities = vim.lsp.protocol.make_client_capabilities()

M.options = {
  on_attach = on_attach_handler,
  capabilities = require("cmp_nvim_lsp").default_capabilities(capabilities)
}

return M
