<p align="center">
Assistant is the shell just better.
</p>

<p align="center">  
Click the ⭐ if you like Assistant and <a href="https://twitter.com/intent/tweet?text=Nice%20xontrib%20for%20the%20xonsh%20shell!&url=https://github.com/wasertech/assistant" target="_blank">tweet</a>.
</p>

## Requirements

You need `python38` with the following requirements:

   - `Python 3.8.13`
      - `prompt-toolkit==2.0.10` # no ptk3 because rasa doesn't support it
      - `xonsh/0.9.27` # latest compatible with ptk2
      - `Rasa 3.1.0` # requires <= py38 and < ptk3
      - `Rasa SDK 3.1.1` # use compatible version with rasa
      - `tts` # use latest compatible with py38
      - `stt` # use latest compatible with py38
      - `assistant`

## Installation

To install `Assistant` use `pip` from `python3.8`:

```bash
pip install assistant
# or: pip install -U git+https://github.com/wasertech/assistant
```

## Usage

Just call `Assistant` like any other shell.

```bash
❯ assistant --help
usage: assistant [-h] [-V] [-c COMMAND] [-i] [-l] [--rc RC [RC ...]] [--no-rc]
                 [--no-script-cache] [--cache-everything] [-D ITEM]
                 [--shell-type SHELL_TYPE] [--timings]
                 [script-file] ...

Assistant

positional arguments:
  script-file           If present, execute the script in script-file and
                        exit.
  args                  Additional arguments to the script specified by
                        script-file.

options:
  -h, --help            Show help and exit.
  -V, --version         Show version information and exit.
  -c COMMAND            Run a single command and exit.
  -i, --interactive     Force running in interactive mode.
  -l, --login           Run as a login shell.
  --rc RC [RC ...]      The xonshrc files to load, these may be either xonsh
                        files or directories containing xonsh files
  --no-rc               Do not load any xonsh RC files.
  --no-script-cache     Do not cache scripts as they are run.
  --cache-everything    Use a cache, even for interactive commands.
  -D ITEM               Define an environment variable, in the form of
                        -DNAME=VAL. May be used many times.
  --shell-type SHELL_TYPE
                        What kind of shell should be used. Possible options:
                        b, best, d, dumb, ptk, prompt-toolkit, prompt_toolkit,
                        rand, random, rl, readline. Warning! If set this
                        overrides $SHELL_TYPE variable.
  --timings             Prints timing information before the prompt is shown.
                        This is useful while tracking down performance issues
                        and investigating startup times.


❯ assistant Hi
Hey, how are you today?

❯ assistant -c "what time is it"
The current time is 12:35 p.m.

❯ assistant -i -l --no-rc --no-script-cache -DPATH="PATH:/share/assistant/"

❯ assistant script.nlp
```

## Examples

### Jaques à dit: répond

```assistant
❯ echo Hello
Hello
❯ say Hello World
Hello World
❯ Hi Assistant.
Hello $USERNAME.
```

### List files

```assistant
❯ What do we have here?
Only dust and sorrow.
I also found a couple dozen files and directories.
Shall I care to print them all?
❯ Please. You can omit the hidden ones though.
Sure, there you go.
[FILES]
```

### Change directory

```assistant
❯ Projects
So rude.
Warpping to your Projects/ now.
❯ Thanks but I really wanted to open project Assistant to change that rude behavior.
Whatever you say.
Shall I use your editor to open this project?
❯ You know me so well.
I'll take that as a yes.
Using neovim to open your project Assistant.
```

## Credits

Thanks to all the projects which make this possible:
- [Xonsh](https://github.com/xonsh/xonsh): the best snail in the jungle
- [RASA](https://github.com/RasaHQ/rasa): so Assistant can answer at all
- [coqui-STT](https://githubb.com/coqui-ai/STT): so you can speak too
- [coqui-TTS](https://githubb.com/coqui-ai/TTS): so Assistant can reply out-loud
- And many many many more.

--------------------

## xontrib promotion (READ and REMOVE THIS SECTION)

After you create the xontrib repository you can do some helpful tasks to spread the word about your xontrib.

**Repository name**. It's a good practice to add `xontrib-` prefix before the name of your repository. It helps Github search find it.

**Add topics to the repository**. To show the xontrib repository in Github Topics please add topics `xonsh` and `xontrib` to the repository "About" setting. Also add thematic topics, for example,  `ssh` if your xontrib helps work with `ssh`.

**Easiest way to publish your xontrib to PyPi via Github Actions**. Users can install your xontrib via `pip install xontrib-myxontrib`. Easiest way to achieve it is to use Github Actions:

1. Register to https://pypi.org/ and [create API token](https://pypi.org/help/#apitoken).
2. Go to repository "Settings" - "Secrets" and your PyPI API token as `PYPI_API_TOKEN` as a "Repository Secret".
3. Click "Actions" link on your Github repository.
   1. Click on "New Workflow"
   2. Click "Configure" on "Publish Python Package" Action.
4. Commit the config without any changes.
5. Now when you create new Release the Github Actions will publish the xontrib to PyPi automatically. Release status will be in Actions sction.

**Add preview image**. Add the image to repository "Settings" - "Options" - "Social preview". It allows to show preview image in Github Topics and social network
**Add xontrib to the xonsh**. To show xontrib name in `xontrib list` in xonsh add it to the [xonsh/xontribs_meta.py](https://github.com/xonsh/xonsh/blob/master/xonsh/xontribs_meta.py).
