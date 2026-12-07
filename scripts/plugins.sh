#!/bin/sh
set -eu
umask 077

apply=false
zsh_only=false
for arg do
  case $arg in
    --apply) apply=true ;;
    --zsh) zsh_only=true ;;
    *) printf 'Usage: dotfiles plugins [--zsh] [--apply]\n' >&2; exit 2 ;;
  esac
done

zsh_dir=${ZSH:-$HOME/.oh-my-zsh}
zsh_custom=${ZSH_CUSTOM:-$zsh_dir/custom}
theme_dir=$zsh_custom/themes/powerlevel10k
tpm_dir=$HOME/.tmux/plugins/tpm

printf 'Frameworks:\n  Oh My Zsh: %s\n  Powerlevel10k: %s\n' "$zsh_dir" "$theme_dir"
if [ "$zsh_only" = false ]; then
  printf '  Optional TPM: %s\n' "$tpm_dir"
fi
[ "$apply" = true ] || exit 0

checkout() (
  repo=$1; commit=$2; destination=$3; entry=$4
  case $destination in
    /*) ;;
    *) printf 'Framework destination must be absolute: %s\n' "$destination" >&2; exit 1 ;;
  esac
  current=$destination
  while [ "$current" != / ]; do
    [ ! -L "$current" ] || { printf 'Refusing symlink: %s\n' "$current" >&2; exit 1; }
    current=${current%/*}; [ -n "$current" ] || current=/
  done
  if [ -e "$destination" ]; then
    [ -r "$destination/$entry" ] || { printf 'Existing framework is incomplete: %s\n' "$destination" >&2; exit 1; }
    printf 'Preserving existing %s\n' "$destination"
    exit 0
  fi

  command -v git >/dev/null || { printf 'Install Git first.\n' >&2; exit 1; }
  mkdir -p "${destination%/*}"
  lock=$destination.dotfiles-lock
  mkdir "$lock" || { printf 'Another framework install is in progress: %s\n' "$destination" >&2; exit 1; }
  trap 'rm -rf "$lock"' EXIT
  trap 'exit 1' HUP INT TERM
  if [ -e "$destination" ] || [ -L "$destination" ]; then
    [ ! -L "$destination" ] && [ -r "$destination/$entry" ] || exit 1
    exit 0
  fi
  staging=$lock/checkout
  git init -q "$staging"
  git -C "$staging" remote add origin "https://github.com/$repo.git"
  git -C "$staging" fetch --depth 1 origin "$commit"
  git -C "$staging" checkout -q --detach FETCH_HEAD
  [ "$(git -C "$staging" rev-parse HEAD)" = "$commit" ] || exit 1
  [ -r "$staging/$entry" ] || exit 1
  mv "$staging" "$destination"
)

checkout ohmyzsh/ohmyzsh d2b7f557cceaddb16ba89bbf8200d8a8df35c4d8 "$zsh_dir" oh-my-zsh.sh
checkout romkatv/powerlevel10k d05a1b00f9a61f9578bf9dc19b8451942dde8734 "$theme_dir" powerlevel10k.zsh-theme
if [ "$zsh_only" = false ]; then
  checkout tmux-plugins/tpm 99469c4a9b1ccf77fade25842dc7bafbc8ce9946 "$tpm_dir" tpm
  printf 'In tmux, press Ctrl-Space then Shift-I to install the configured TPM plugins.\n'
fi
