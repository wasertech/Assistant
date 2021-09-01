#!/usr/bin/env zsh
banner=(
"    ___              _      __              __ "
"   /   |  __________(_)____/ /_____ _____  / /_"
'  / /| | / ___/ ___/ / ___/ __/ __ `/ __ \/ __/'
" / ___ |(__  |__  ) (__  ) /_/ /_/ / / / / /_  "
"/_/  |_/____/____/_/____/\__/\__,_/_/ /_/\__/  "
""
)
version="latest"

# $LANG >> $lang, $loc
i18n=($(echo $LANG | tr "." "\n"))
if test ${i18n[2]} != "UTF-8"; then
    echo "You must use UTF-8."
    exit 8
fi
l10n=($(echo ${i18n[1]} | tr "_" "\n"))
lang=${l10n[1]}
loc=${l10n[2]}
# fr_CH.UTF-8 >> fr, CH
# en_US.UTF-8 >> en, US

if [ $lang = "fr" ]; then
    GIT_MODEL="git@gitlab.com:waser-technologies/models/fr/nlu.git"
    MODEL_LANGUAGE="french"
else
    GIT_MODEL="git@gitlab.com:waser-technologies/models/en/nlu.git"
    MODEL_LANGUAGE="english"
fi

# prints centered: [ version number ]
print_version() {
    printf "%*s\n" $(( (${#version} + 4 + ${COLUMNS}) / 2))  "[ $version ]"
    echo -e "\n\n"
}

# prints centerd: $banner + version
print_banner() {
    echo -e "\n\n\n"
    for i in ${banner}; do
        printf "%*s\n" $(( (${#i} + ${COLUMNS}) / 2)) "$i"
    done
    echo -e "\n"
    print_version
}

#BTW do you arch ?
check_for_arch() {
    clear
    print_banner
    echo -e "\n"
    if [ -f "/etc/arch-release" ]; then
        release=$(cat '/etc/arch-release')
        echo "BTW, I use ${release}."
        sleep 0.5
    else
        echo "Assistant: You should use Arch Linux."
        exit 1
    fi
    echo -e "\n"
}

# How would you love me to install something without it ?
check_for_connectivity() {
    clear
    print_banner
    echo -e "\n"
    if ping -c 1 8.8.8.8 >/dev/null 2>&1; then
        echo "I'll just borrow your Internet connection for a while."
        sleep 0.5
    else
        echo "Assistant: Sorry Pal."
        echo "Assistant: You need Internet to install anything theses days."
        exit 2
    fi
}

# I know this is wierd
# But rasa needs py38 for now so py39 and 38 share the same pip site packages
# In practice this doesn't impact my workflow
# Sure I don't like it but I like rasa so there is no choice here
# If you find having Python 3.9 and 3.8 installed at the same time anoying or doesn't work for you
# I recommend you wait for rasa to update before using Assistant
ensure_pip_py38() {
    clear
    print_banner
    echo -e "\nChecking for pip\n"
    sudo pacman -S --noconfirm yay python-pip
    yay -S --noconfirm python38
    python3.8 -m pip install -U pip
}

print_banner
check_for_arch
check_for_connectivity
ensure_pip_py38


# This is a handy way to make the user wait nicely
. <(curl -sLo- "https://git.io/progressbar")

bar::start

# Recipe to install + some chit chat to make the wait more pleasant
StuffToDo=(
    "echo 'Preparing to install Assistant'"
    "sleep 2 && echo 'This process is going to take some time'"
    "sleep 1 && echo 'Please be patient'"
    "sleep 1 && echo 'I need to download and install everything'"
    "sleep 1 && echo 'Starting the download now'"
    "sleep 1 && echo 'Downloading files'"

    "sleep 1 && echo 'Downloading Assistant'"
    "git clone git@gitlab.com:waser-technologies/technologies/assistant.git /tmp/assistant"
    "echo 'Downloading dependencies for Assistant'"
    "python3.8 -m pip install -r /tmp/assistant/requirements.txt"
    "python3.8 -m pip install --no-binary :all: psutil" # with a python so out of date no wonder you have to build your packages yourself

    "echo 'Copying files'"
    "sleep 1 && sudo cp -f /tmp/assistant/assistant /usr/bin/assistant && echo 'Copying file (1/1) [.]'"
    "echo 'Removing old files'"
    "sleep 1 && trash -rf /tmp/assistant/"

    "echo 'Installing sub-modules now'"
)

TotalSteps=${#StuffToDo[@]}

for Stuff in ${StuffToDo[@]}; do
    out=$(tail -c 47 <<< $(eval "${Stuff}" 2>>/var/log/assistant))
    clear
    print_banner    
    printf "%*s\n" $(( (${#out} + ${COLUMNS}) / 2)) "$out"
    StepsDone=$((${StepsDone:-0}+1))
    bar::status_changed $StepsDone $TotalSteps
done

bar::stop

echo 'Installing Speech Recognition Tools'
d=$(mktemp -d); cd ${d} && git archive --remote=git@gitlab.com:waser-technologies/technologies/deepspeech.git HEAD |  tar xvf - tools/install.zsh;chmod +x ${d}/tools/install.zsh;sudo zsh ${d}/tools/install.zsh;cd;\rm -rf ${d};echo 'DeepSpeech has been installed'

echo 'Installing Text to Speech Engine'
d=$(mktemp -d); cd ${d} && git archive --remote=git@gitlab.com:waser-technologies/technologies/say.git HEAD |  tar xvf - tools/install.zsh;chmod +x ${d}/tools/install.zsh;sudo zsh ${d}/tools/install.zsh;cd;\rm -rf ${d};echo 'Say has been installed.'

echo 'Installing Natural Language Understanding Toolkit'
d=$(mktemp -d); cd ${d} && git archive --remote=git@gitlab.com:waser-technologies/technologies/answer.git HEAD |  tar xvf - tools/install.zsh;chmod +x ${d}/tools/install.zsh;sudo zsh ${d}/tools/install.zsh;cd;\rm -rf ${d};echo 'Answer has been installed.'
