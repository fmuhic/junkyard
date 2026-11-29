return {
  {
    -- pyworks needs its own fork of molten, which fixes cells getting stuck on "On Hold".
    -- It also needs :MoltenInit to exist when it starts, so molten must not be lazy-loaded.
    "jeryldev/molten-nvim",
    build = ":UpdateRemotePlugins",
    lazy = false,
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
