import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MANAGER = os.environ.get('DOTFILES_CHEZMOI') or shutil.which('chezmoi')


@unittest.skipUnless(MANAGER, 'Set DOTFILES_CHEZMOI to the verified chezmoi binary')
class InstallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve() / 'home'
        self.home.mkdir()
        self.env = os.environ.copy()
        self.env.update(HOME=str(self.home), DOTFILES_SOURCE=str(ROOT),
                        DOTFILES_CHEZMOI=str(Path(MANAGER).resolve()),
                        XDG_CONFIG_HOME=str(self.home / '.config'),
                        XDG_DATA_HOME=str(self.home / '.local/share'),
                        XDG_STATE_HOME=str(self.home / '.local/state'),
                        XDG_CACHE_HOME=str(self.home / '.cache'),
                        ZDOTDIR=str(self.home), PATH='/usr/bin:/bin:/usr/sbin:/sbin')
        self.env.update(TERM='xterm-256color')
        for key in ('ZSH', 'ZSH_CUSTOM', 'POWERLEVEL9K_DISABLE_CONFIGURATION_WIZARD'):
            self.env.pop(key, None)
        # Most tests use existing frameworks to keep filesystem checks offline.
        # CI also fetches the real pinned framework commits into an empty home.
        self.framework = self.home / '.oh-my-zsh'
        theme = self.framework / 'custom/themes/powerlevel10k/powerlevel10k.zsh-theme'
        theme.parent.mkdir(parents=True)
        theme.touch()
        (self.framework / 'oh-my-zsh.sh').write_text('p10k() { :; }\n')

    def run_script(self, script, *args):
        return subprocess.run(['sh', str(ROOT / script), *args], env=self.env,
                              text=True, capture_output=True)

    def apply(self):
        result = self.run_script('scripts/manage.sh', 'apply', '--yes')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_bootstrap_installs_by_default_with_unattended_confirmation(self):
        result = self.run_script('install.sh', '--source', str(ROOT), '--yes')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Dotfiles applied successfully', result.stdout)
        self.assertTrue((self.home / '.zshrc').exists())
        self.assertTrue((self.home / '.local/bin/dotfiles').exists())

    def test_bootstrap_dry_run_and_preview_leave_configs_unchanged(self):
        shutil.rmtree(self.framework)
        existing = self.home / '.zshrc'
        existing.write_text('# keep my settings\n')
        for flag in ('--dry-run', '--preview'):
            with self.subTest(flag=flag):
                result = self.run_script('install.sh', '--source', str(ROOT), flag)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('Preview only', result.stdout)
                self.assertEqual(existing.read_text(), '# keep my settings\n')
                self.assertFalse((self.home / '.local/bin/dotfiles').exists())
                self.assertFalse((self.home / '.local/state/john-dotfiles/backups').exists())
                self.assertFalse(self.framework.exists())

    def test_preview_cannot_be_combined_with_install_confirmation(self):
        for flags in [('--dry-run', '--yes'), ('--yes', '--preview'),
                      ('--apply', '--dry-run'), ('--preview', '--apply')]:
            with self.subTest(flags=flags):
                result = self.run_script('install.sh', '--source', str(ROOT), *flags)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertFalse((self.home / '.zshrc').exists())

    def test_apply_backs_up_conflicts_preserves_local_files_and_is_idempotent(self):
        (self.home / '.zshrc').write_text('# previous settings\n')
        local = self.home / '.config/shell/path.local.sh'
        local.parent.mkdir(parents=True)
        local.write_text('# machine settings\n')
        self.apply()
        backups = list((self.home / '.local/state/john-dotfiles/backups').glob('*/files.tar.gz'))
        self.assertEqual(len(backups), 1)
        with tarfile.open(backups[0]) as archive:
            self.assertEqual(archive.extractfile('.zshrc').read(), b'# previous settings\n')
        self.assertEqual(local.read_text(), '# machine settings\n')
        result = self.run_script('scripts/manage.sh', 'diff')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')
        self.apply()
        self.assertEqual(self.run_script('scripts/manage.sh', 'diff').stdout, '')

    def test_symlink_ancestor_is_rejected_without_touching_target(self):
        outside = Path(self.temp.name) / 'outside'
        outside.mkdir()
        (self.home / '.config').symlink_to(outside, target_is_directory=True)
        result = self.run_script('scripts/manage.sh', 'apply', '--yes')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('symlink', result.stderr)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertFalse((self.home / '.zshrc').exists())

    def test_applied_startup_loads_helpers_in_each_shell(self):
        self.apply()
        for shell in ('bash', 'zsh'):
            executable = shutil.which(shell)
            if not executable:
                continue
            flags = ['--noprofile', '--rcfile', str(self.home / '.bashrc')] if shell == 'bash' else ['-d']
            result = subprocess.run([executable, *flags, '-ic',
                                     'type path_prepend >/dev/null && type with_path >/dev/null'],
                                    env=self.env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which('zsh'), 'Zsh is unavailable')
    def test_managed_prompt_default_and_local_override(self):
        self.apply()
        default = self.home / '.config/zsh/p10k.zsh'
        self.assertTrue(default.is_file())
        self.assertNotIn('POWERLEVEL9K', (self.home / '.zshrc').read_text())
        custom = self.home / '.p10k.zsh'
        self.assertFalse(custom.exists())

        def check(body):
            result = subprocess.run(['zsh', '-dic', body], env=self.env,
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)

        check('[[ $ZSH_THEME == powerlevel10k/powerlevel10k && '
              '$POWERLEVEL9K_MODE == ascii && '
              '$POWERLEVEL9K_DISABLE_CONFIGURATION_WIZARD == true ]]')
        custom.write_text('typeset -g POWERLEVEL9K_MODE=compatible\n')
        self.apply()
        self.assertEqual(custom.read_text(), 'typeset -g POWERLEVEL9K_MODE=compatible\n')
        check('[[ $POWERLEVEL9K_MODE == compatible ]]')

    def test_backup_directory_symlink_is_rejected_before_writes(self):
        outside = Path(self.temp.name).resolve() / 'outside'
        outside.mkdir()
        state = self.home / '.local/state/john-dotfiles'
        state.mkdir(parents=True)
        (state / 'backups').symlink_to(outside, target_is_directory=True)
        result = self.run_script('scripts/manage.sh', 'apply', '--yes')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('symlink', result.stderr)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertFalse((self.home / '.zshrc').exists())

    def test_tools_plan_does_not_install(self):
        result = self.run_script('scripts/manage.sh', 'tools')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Tool plan', result.stdout)
        self.assertFalse((self.home / '.local/bin').exists())


if __name__ == '__main__':
    unittest.main()
