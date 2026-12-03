require "open3"
require "tmpdir"
require "yaml"

ZAPREGA = "zoltanmaric/zaprega"
SHARED_HEADING = "## Shared instructions from Zaprega"
TEMPLATE = ".github/pull_request_template.md"
SHARED_TEMPLATE = ".agents/skills/pull-request/references/pull_request_template.md"

def split_at_heading(content, heading)
  lines = content.lines
  matches = lines.each_index.select { |index| lines[index].chomp == heading }
  abort "Expected one heading: #{heading}" unless matches.length == 1

  index = matches.first
  [lines[0..index].join, lines[(index + 1)..-1].join]
end

def git_output(*args)
  output, status = Open3.capture2("git", *args)
  abort "git #{args.join(' ')} failed" unless status.success?
  output
end

def deployed_paths(lock)
  dependency = YAML.safe_load(lock).fetch("dependencies").find do |entry|
    entry.fetch("repo_url") == ZAPREGA
  end
  abort "No #{ZAPREGA} entry in apm.lock.yaml" unless dependency

  dependency.fetch("deployed_files").select { |path| path.start_with?(".agents/skills/") }
end

case ARGV
when ["check"], ["refresh"]
  dependencies = YAML.safe_load(File.read("apm.yml")).fetch("dependencies").fetch("apm")
  abort "Zaprega must follow #{ZAPREGA}#main." unless dependencies.include?("#{ZAPREGA}#main")

  local_rules, shared_rules = split_at_heading(
    File.binread("AGENTS.md"), SHARED_HEADING
  )
  Dir.mktmpdir("zaprega-rules-") do |scratch|
    system("apm", "compile", "--target", "codex,claude", "--root", scratch, exception: true)
    _, generated_rules = split_at_heading(
      File.binread(File.join(scratch, "AGENTS.md")), '## Files matching `**`'
    )
    abort "APM compiled an empty shared section" if generated_rules.strip.empty?

    template = File.binread(SHARED_TEMPLATE)
    if ARGV == ["refresh"]
      File.binwrite("AGENTS.md", local_rules + generated_rules)
      File.binwrite(TEMPLATE, template)
    else
      abort "AGENTS.md shared rules differ from APM output" unless shared_rules == generated_rules
      abort "#{TEMPLATE} differs from Zaprega's template" unless File.binread(TEMPLATE) == template
    end
  end
when ["verify-staged"]
  base_rules, = split_at_heading(git_output("show", "HEAD:AGENTS.md"), SHARED_HEADING)
  staged_rules, = split_at_heading(git_output("show", ":AGENTS.md"), SHARED_HEADING)
  abort "Zaprega update changed Copper Sushi's local instructions" unless base_rules == staged_rules

  old_paths = deployed_paths(git_output("show", "HEAD:apm.lock.yaml"))
  new_paths = deployed_paths(git_output("show", ":apm.lock.yaml"))
  allowed = ["AGENTS.md", TEMPLATE, "apm.lock.yaml"] + old_paths + new_paths
  changes = git_output("diff", "--cached", "--no-renames", "--name-only", "-z").split("\0")
  unexpected = changes - allowed
  abort "Unexpected Zaprega update paths: #{unexpected.inspect}" unless unexpected.empty?
else
  abort "Usage: ruby #{$PROGRAM_NAME} check|refresh|verify-staged"
end
