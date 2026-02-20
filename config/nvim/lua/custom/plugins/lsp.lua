return {
  {
    "neovim/nvim-lspconfig",
    dependencies = {
      "williamboman/mason.nvim",
      "williamboman/mason-lspconfig.nvim",
    },
    config = function()
      local server_config = require("custom.plugins.lsp_servers.config")
      server_config.initialize()

      -- Setup Keymaps via LspAttach autocmd
      vim.api.nvim_create_autocmd('LspAttach', {
        callback = function(args)
          local bufnr = args.buf
          local client = vim.lsp.get_client_by_id(args.data.client_id)

          -- Rust-specific keymaps
          if client and client.name == "rust-analyzer" then
            vim.keymap.set("n", "<C-space>", "<cmd>RustLsp hover actions<CR>", { buffer = bufnr })
            vim.keymap.set("n", "<Leader>a", "<cmd>RustLsp codeAction<CR>", { buffer = bufnr })
          end
        end,
      })

      local servers = { "lua_ls", "jsonls", "pyright", "clangd", "gopls", "ts_ls" }

      for _, server in ipairs(servers) do
        local opts = vim.tbl_deep_extend("force", server_config.options, {})

        -- Load server-specific overrides
        local has_custom, custom_opts = pcall(require, "custom.plugins.lsp_servers." .. server)
        if has_custom then
          opts = vim.tbl_deep_extend("force", opts, custom_opts)
        end

        vim.lsp.config(server, opts)
        vim.lsp.enable(server)
      end
    end
  },

  {
    'mrcjkb/rustaceanvim',
    version = '^8',
    lazy = false,
    config = function()
      local server_config = require("custom.plugins.lsp_servers.config")

      vim.g.rustaceanvim = {
        server = {
          default_settings = {
            ['rust-analyzer'] = {
              -- Add specific rust-analyzer settings here if needed
            },
          },
        },
      }
    end
  }
}
