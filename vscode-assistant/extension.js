const vscode = require('vscode');
const path = require('path');

function getWorkspaceFolder() {
  const folders = vscode.workspace.workspaceFolders;
  return folders && folders.length > 0 ? folders[0].uri.fsPath : process.cwd();
}

function activate(context) {
  const openTerminalCmd = vscode.commands.registerCommand('assistant.openTerminal', () => {
    const cwd = getWorkspaceFolder();
    const term = vscode.window.createTerminal({
      name: 'Assistant',
      cwd,
      shellPath: 'assistant',
      shellArgs: ['-n']
    });
    term.show(true);
  });

  const openTerminalDevCmd = vscode.commands.registerCommand('assistant.openTerminalDev', () => {
    const cwd = getWorkspaceFolder();
    const term = vscode.window.createTerminal({
      name: 'Assistant (dev)',
      cwd,
      shellPath: './.venv/bin/assistant',
      shellArgs: ['-n']
    });
    term.show(true);
  });
  
  const openNewWindowCmd = vscode.commands.registerCommand('assistant.openNewWindow', async () => {
    const cwd = getWorkspaceFolder();
    await vscode.commands.executeCommand('vscode.openFolder', vscode.Uri.file(cwd), {
      forceNewWindow: true
    });
  });

  const openCopilotAgentCmd = vscode.commands.registerCommand('assistant.openCopilotAgent', async () => {
    // Adaptez le nom d'agent selon votre définition workspace (.github/agents/assistant.agent.md)
    const prompt = '@assistant ';
    try {
      await vscode.commands.executeCommand('workbench.action.chat.open', {
        query: prompt,
        isPartialQuery: true
      });
    } catch {
      await vscode.commands.executeCommand('workbench.action.chat.open');
    }
  });

  context.subscriptions.push(openTerminalCmd, openTerminalDevCmd, openNewWindowCmd, openCopilotAgentCmd);
}

function deactivate() {}

module.exports = {
  activate,
  deactivate
};