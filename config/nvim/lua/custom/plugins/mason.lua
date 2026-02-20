return {
  "williamboman/mason.nvim",
  opts = {
    ui = {
      icons = {
          package_installed = "✓",
          package_pending = "➜",
          package_uninstalled = "✗"
      }
    }
  },
  ensure_installed = {
      "clangd",
      "lua_ls",
      "pyright",
      "rust_analyzer"
  },
  config = function()
    require('mason').setup({
      registries = {
        'github:Crashdummyy/mason-registry',
        'github:mason-org/mason-registry',
      },
    })
  end
}
