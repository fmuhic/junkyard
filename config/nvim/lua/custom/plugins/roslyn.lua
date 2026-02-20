return {
    "seblyng/roslyn.nvim",
    enabled = true,
    ft = "cs", -- Filetype for which this plugin should be active
    opts = {
      filewatching = "roslyn"
    }
    -- config = function()
    --     require("roslyn").setup({
    --         -- Optional: Add any specific Roslyn settings here
    --         -- settings = {
    --         --    dotnet = {
    --         --        sdk = {
    --         --            -- Path to your .NET SDK if not in default location
    --         --        }
    --         --    }
    --         -- }
    --     })
    -- end
}
