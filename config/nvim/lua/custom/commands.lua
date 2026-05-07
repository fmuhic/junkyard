local MACRO_COLUMN = 100 -- Default column for :SlashLine

vim.api.nvim_create_user_command("SlashLine", function(opts)
  local target_col = tonumber(opts.args) or MACRO_COLUMN
  local start_line = opts.line1 - 1
  local end_line = opts.line2
  local lines = vim.api.nvim_buf_get_lines(0, start_line, end_line, false)
  local new_lines = {}

  for _, line in ipairs(lines) do
    -- AGGRESSIVE CLEANUP: 
    -- This regex [%s\\]*$ removes all trailing spaces AND all backslashes.
    -- This "resets" the line so we can realign it from scratch.
    local clean_line = line:gsub("[%s\\]*$", "")
    local current_width = vim.fn.strdisplaywidth(clean_line)

    if current_width < target_col then
      -- Calculate exact padding to hit target_col
      local padding_len = target_col - current_width - 1
      local padding = string.rep(" ", math.max(0, padding_len))
      table.insert(new_lines, clean_line .. padding .. "\\")
    else
      -- If the line is already longer than the target, just add one space + slash
      table.insert(new_lines, clean_line .. " \\")
    end
  end

  vim.api.nvim_buf_set_lines(0, start_line, end_line, false, new_lines)
end, {
  range = true,
  nargs = "?",
  desc = "Align backslashes for preprocessor macros",
})
