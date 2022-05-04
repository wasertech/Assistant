#!/usr/bin/env zsh

sourcePath=$1
exportPath=$2

. <(curl -sLo- "https://git.io/progressbar")

n=`ls $sourcePath | grep ".wav" | wc -l`

bar::start

echo "Copying ${n} wav file(s)."

for w in ${sourcePath}/*.wav; do
	i=$((${i:-0}+1))
	bar::status_changed $i $n
	mv $w $exportPath
done

bar::stop

echo "Copy of ${n} file(s) has been completed."
