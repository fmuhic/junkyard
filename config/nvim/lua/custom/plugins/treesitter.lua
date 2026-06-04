return {
  "nvim-treesitter/nvim-treesitter",
  branch = "main",
  build = ":TSUpdate",
  lazy = false,
  config = function()
    require("nvim-treesitter").install({
      "lua", "bash", "diff", "dockerfile", "gitattributes", "gitignore",
      "glsl", "go", "gomod", "gowork", "graphql", "haskell", "html",
      "http", "java", "javascript", "json", "json5", "kotlin", "latex",
      "llvm", "make", "markdown", "ninja", "php", "prisma", "python",
      "r", "regex", "scss", "sql", "svelte", "toml", "tsx", "typescript",
      "vim", "vue", "yaml", "cmake", "css", "c", "cpp", "c_sharp", "rust",
    }):wait(30000)

    vim.api.nvim_create_autocmd("FileType", {
      group = vim.api.nvim_create_augroup("treesitter_setup", { clear = true }),
      pattern = "*",
      callback = function(args)
        pcall(vim.treesitter.start, args.buf)
        vim.bo[args.buf].indentexpr = "v:lua.require'nvim-treesitter'.indentexpr()"
      end,
    })
  end,
}
