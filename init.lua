-- Rex plugin: read the documents your agent writes, beside the agent.
--
--   require("plugins.plainly").setup{ key = "cmd+shift+r" }
--
-- Options:
--   key      a key for "Read a Document" (default: none)
--   ratio    the share of the pane it takes, from 0 to 1 (default: 0.55)
--   command  how to run plainly, if it isn't on your shell's PATH (default: "plainly")
local M = {}

function M.setup(opts)
  opts = opts or {}
  rex.action{
    name        = "plainly",
    title       = "Read a Document",
    description = "Open the Markdown your agent just wrote, with the point first",
    category    = "Tools",
    keywords    = "markdown md plan report spec summary",
    run         = function(ctx)
      if not ctx.block_id then error("Focus the agent's pane first", 0) end
      local result, err = rex.session.new_split{
        anchor_id = ctx.block_id,
        direction = "horizontal",
        side      = "after",
        ratio     = 1 - (opts.ratio or 0.55),
        focus     = true,
        layout    = rex.layout.block{
          flavor  = "com.superlogical.terminal.shell",
          label   = "Document",
          options = { command = { opts.command or "plainly", "--to", ctx.block_id } },
        },
      }
      if not result then error(err, 0) end
    end,
  }
  if opts.key then rex.bind(opts.key, "plainly") end
end

return M
