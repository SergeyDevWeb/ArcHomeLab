"""Small adaptive phosphor-green terminal panels; plain text in redirected output."""
import os
import shutil
import sys
import textwrap


def interactive():
 return sys.stdout.isatty() and os.environ.get('TERM','')!='dumb'


def panel(title, lines):
 width=max(12,min(96,shutil.get_terminal_size((80,24)).columns-1))
 inner=width-4
 color=interactive() and 'NO_COLOR' not in os.environ
 normal='\033[0;32;40m' if color else ''
 bright='\033[1;32;40m' if color else ''
 reset='\033[0m' if color else ''
 if not interactive():
  print('\n'+title)
  for line in lines:print(line)
  return
 print(normal+'╔'+'═'*(width-2)+'╗'+reset)
 for line in [title,'─'*inner,*lines]:
  chunks=textwrap.wrap(line,width=inner,replace_whitespace=False,drop_whitespace=True) or ['']
  for chunk in chunks:
   ink=bright if line==title or line.startswith('>') else normal
   print(normal+'║ '+ink+chunk.ljust(inner)+normal+' ║'+reset)
 print(normal+'╚'+'═'*(width-2)+'╝'+reset)


def clear():
 if interactive():print('\033[2J\033[H',end='',flush=True)


def prompt(label='Команда > '):
 color=interactive() and 'NO_COLOR' not in os.environ
 try:
  return input(('\033[1;32;40m' if color else '')+label)
 finally:
  if color:print('\033[0m',end='',flush=True)


def notice(message, title='SYSTEM MESSAGE'):
 panel(title,str(message).splitlines())


def screen(title, lines):
 clear()
 panel(title,lines)


def report_progress(label, completed=None, total=None):
 """Structured status for the TUI and a readable line for CLI callers."""
 import json
 if os.environ.get('ARCLAB_PROGRESS') == '1':
  print('ARCLAB_PROGRESS '+json.dumps({'label':label,'completed':completed,'total':total},ensure_ascii=False),flush=True)
 else:
  print(label,flush=True)
