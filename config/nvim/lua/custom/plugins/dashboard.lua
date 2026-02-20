return {
  'nvimdev/dashboard-nvim',
  event = 'VimEnter',
  dependencies = {
    'nvim-tree/nvim-web-devicons'
  },
  config = function()
    local home = os.getenv('HOME')
    require('dashboard').setup {
      theme = 'doom',
      preview = {
        command = 'cat | lolcat -F 0.3',
        file_path = home .. '/.config/nvim/static/neovim.cat',
        file_height = 11,
        file_width = 70,
        -- Fix: Disable preview if window is too small to prevent the 'col' index error
        disabled = vim.o.columns < 100,
      },
      config = {
        header = {}, -- Kept empty as per your config
        center = {
          {
            icon = '  ',
            desc = 'Update                ',
            action = 'Lazy update',
            key = 'u',
          },
          {
            icon = '  ',
            desc = 'Projects              ',
            action = 'Telescope project',
            key = 'q',
          },
          {
            icon = '  ',
            desc = 'Files                 ',
            action = 'Telescope find_files find_command=rg,--hidden,--files',
            key = 'p',
          },
          {
            icon = '  ',
            desc = 'Words                 ',
            action = 'Telescope live_grep',
            key = 'w',
          },
          {
            icon = '  ',
            desc = 'Dotfiles              ',
            action = 'cd ' .. home ..'/.config/nvim | e init.lua',
            key = 'd',
          },
        },
        footer = { vim.fn.strftime("%Y-%m-%d %H:%M:%S") },
      }
    }

    -- Set keymaps after setup
    local opts = { noremap = true, silent = true }
    vim.keymap.set('n', '<leader>pu', '<cmd>Lazy update<cr>', opts)
    vim.keymap.set('n', '<leader>pq', '<cmd>Telescope project<cr>', opts)
    vim.keymap.set('n', '<leader>pp', '<cmd>Telescope find_files find_command=rg,--hidden,--files<cr>', opts)
    vim.keymap.set('n', '<leader>pw', '<cmd>Telescope live_grep<cr>', opts)
    vim.keymap.set('n', '<leader>pd', '<cmd>cd ~/.config/nvim | e init.lua<cr>', opts)

    vim.api.nvim_create_autocmd("BufLeave", {
      callback = function()
        if vim.bo.filetype == "dashboard" then
          pcall(vim.api.nvim_del_augroup_by_name, "dashboard_preview_resize")
        end
      end,
    })
  end
}
