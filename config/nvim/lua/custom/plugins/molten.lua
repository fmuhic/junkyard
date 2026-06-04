return {
  {
    "benlubas/molten-nvim",
    version = "^1.0.0", -- Recommended by the author to stick to releases
    build = ":UpdateRemotePlugins",
    init = function()
      -- These configuration options are optional but highly recommended by the plugin author
      vim.g.molten_image_provider = "image.nvim"
      vim.g.molten_output_win_max_height = 20
    end,
    keys = {
      { "<leader>mi", ":MoltenInit<CR>", desc = "Initialize Molten" },
      { "<leader>me", ":MoltenEvaluateOperator<CR>", desc = "Evaluate Operator" },
      { "<leader>rl", ":MoltenEvaluateLine<CR>", desc = "Evaluate Line" },
      { "<leader>rr", ":MoltenReevaluateCell<CR>", desc = "Re-evaluate Cell" },
      { "<leader>mv", ":<C-u>MoltenEvaluateVisual<CR>", mode = "v", desc = "Evaluate Visual" },
      { "<leader>mh", ":MoltenHideOutput<CR>", desc = "Hide Molten Output" },
      { "<leader>md", ":MoltenDelete<CR>", desc = "Delete Molten Cell" },
    },
  },
}
