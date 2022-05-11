#!/usr/bin/env python
import setuptools
from assistant import __version__

try:
    with open('README.md', 'r', encoding='utf-8') as fh:
        long_description = fh.read()
except (IOError, OSError):
    long_description = 'Your shell but better.'

version = __version__

setuptools.setup(
    name='assistant',
    version=version,
    license='MIT',
    author='Danny Waser',
    author_email='danny@waser.tech',
    description="Forget your shell.",
    long_description=long_description,
    long_description_content_type='text/markdown',
    python_requires='>=3.6,<3.9',
    install_requires=['xonsh==0.9.21', 'dmt', 'prompt-toolkit==2.0.10'],
    packages=['assistant', 'assistant.ptk_shell', 'assistant.nlp', 'xontrib'],
    package_dir={'xontrib': 'xontrib'},
    package_data={'xontrib': ['*.xsh']},
    platforms='any',
    entry_points={
        'console_scripts': [
            'assistant = assistant.main:main',
        ]
    },
    url='https://github.com/waser-technologies/technologies/assistant',
    project_urls={
        "Documentation": "https://github.com/wasertech/assistant/blob/master/README.md",
        "Code": "https://github.com/wasertech/assistant",
        "Issue tracker": "https://github.com/wasertech/assistant/issues",
    },
    classifiers=[
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.6",
        "Programming Language :: Python :: 3.7",
        "Programming Language :: Python :: 3.8",
        "License :: OSI Approved :: MIT License",
        "Operating System :: OS Independent",
        "Topic :: System :: Shells",
        "Topic :: System :: System Shells",
        "Topic :: Terminals",
    ]
)
