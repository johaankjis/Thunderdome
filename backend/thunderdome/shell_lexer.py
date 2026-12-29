"""Recognize literal shell words without evaluating the script."""

from dataclasses import dataclass, field


# After one of these, later commands on the line may never run.
BRANCHES = {"if", "then", "else", "elif", "while", "until", "for", "case", "do", "exit", "return", "exec", "set"}


@dataclass
class Word:
    text: str
    literal: bool
    bare: bool = True
    assignment: bool = False


@dataclass
class Command:
    words: list = field(default_factory=list)
    redirects: list = field(default_factory=list)
    pipe: bool = False
    conditional: bool = False


@dataclass
class Frame:
    end: str = ""
    quote: str = ""
    word: list = field(default_factory=list)
    active: bool = False
    literal: bool = True
    bare: bool = True
    assignment: bool = False
    command: Command = field(default_factory=Command)
    commands: list = field(default_factory=list)
    pending: list = field(default_factory=list)
    redirect: str = ""
    descriptor: str = ""
    chained: bool = False
    branched: bool = False

    def finish_command(self):
        self.command.conditional = self.chained or self.branched
        words = self.command.words
        if words and words[0].bare and words[0].text in BRANCHES:
            self.branched = True
        self.commands.append(self.command)

    def finish_word(self):
        if not self.active:
            return
        word = Word("".join(self.word), self.literal, self.bare, self.assignment)
        if self.redirect in {"<<", "<<-"}:
            self.pending.append((self.command, len(self.command.redirects), word.text, self.redirect == "<<-"))
            self.command.redirects.append((self.descriptor + "<<", None))
        elif self.redirect:
            self.command.redirects.append((self.descriptor + self.redirect, word))
        else:
            self.command.words.append(word)
        self.word.clear()
        self.active = False
        self.literal = True
        self.bare = True
        self.assignment = False
        self.redirect = ""
        self.descriptor = ""


def lex(script):
    """Return literal invocations, with substitution bodies in their own groups."""
    groups = []
    frames = [Frame()]
    index = 0
    while index < len(script):
        frame = frames[-1]
        char = script[index]
        pair = script[index:index + 2]
        index += 1
        if frame.quote == "'":
            if char == "'":
                frame.quote = ""
            else:
                frame.word.append(char)
            continue
        if char == "\\":
            if index == len(script):
                return []
            following = script[index]
            if frame.quote == '"' and following not in '\\"$`\n':
                frame.word.append(char)
            else:
                index += 1
                if following != "\n":
                    frame.active = True
                    frame.word.append(following)
                    frame.bare = False
            continue
        if char == frame.end and not frame.quote:
            frame.finish_word()
            if frame.redirect or frame.pending:
                return []
            frame.finish_command()
            groups.append(frame.commands)
            frames.pop()
            continue
        if (pair == "$(" or char == "`") and frame.redirect not in {"<<", "<<-"}:
            if pair == "$(" and script[index:index + 2] == "((":
                return []  # Arithmetic expansion uses a different grammar.
            frame.active = True
            frame.literal = False
            frame.word.append("$")
            frame.bare = False
            frames.append(Frame(")" if pair == "$(" else "`", branched=frame.chained or frame.branched))
            index += pair == "$("
            continue
        if frame.quote or char in "'\"":
            frame.active = True
            if char == frame.quote:
                frame.quote = ""
            elif frame.quote:
                frame.word.append(char)
                if char == "$" and frame.redirect not in {"<<", "<<-"}:
                    frame.literal = False
            else:
                frame.quote = char
                frame.bare = False
            continue
        if char == "#" and not frame.active:
            following = script.find("\n", index)
            index = len(script) if following < 0 else following
        elif char in "<>":
            descriptor = ""
            if frame.active and frame.bare and all(piece.isascii() and piece.isdecimal() for piece in frame.word):
                descriptor = "".join(frame.word)
                frame.word.clear()  # Optional file descriptor before a redirection.
                frame.active = False
                frame.literal = True
            frame.finish_word()
            if frame.redirect:
                return []
            if pair in {"<<", ">>", "<&", ">&", "<>", ">|"}:
                index += 1
                if pair == "<<" and script[index:index + 1] in {"-", "<"}:
                    pair += script[index]
                    index += 1
            else:
                pair = char
            frame.redirect = pair
            frame.descriptor = descriptor
        elif char in "\n;&|()":
            frame.finish_word()
            if frame.redirect:
                return []
            if frame.command.words and frame.command.words[0].bare:
                if frame.command.words[0].text == "function":
                    return []  # Function bodies are declarations until called.
                if char == "(" and frame.command.words[-1].text not in {"if", "while", "until", "then", "do", "else"}:
                    return []
            frame.command.pipe = char == "|" and pair != "||"
            frame.finish_command()
            frame.command = Command()
            if pair in {"&&", "||"}:
                frame.chained = True
            elif char in "\n;&":
                frame.chained = False
            if pair in {"&&", "||", "|&"}:
                index += 1
            if char == "(":
                frames.append(Frame(")", branched=frame.chained or frame.branched))
            elif char == ")":
                return []
            elif char == "\n":
                for command, slot, delimiter, strip_tabs in frame.pending:
                    body = []
                    while index < len(script):
                        end = script.find("\n", index)
                        if end < 0:
                            end = len(script)
                        line = script[index:end]
                        index = min(end + 1, len(script))
                        if strip_tabs:
                            line = line.lstrip("\t")
                        if line == delimiter:
                            operator, _ = command.redirects[slot]
                            command.redirects[slot] = operator, Word("\n".join(body), True)
                            break
                        body.append(line)
                    else:
                        return []
                frame.pending.clear()
        elif char.isspace():
            frame.finish_word()
        else:
            frame.active = True
            if char == "=" and frame.bare and not frame.assignment:
                name = "".join(frame.word)
                frame.assignment = name.isascii() and name.isidentifier()
                frame.bare = False  # Only the first unquoted equals can start an assignment.
            frame.word.append(char)
            if char in "$*?[" and frame.redirect not in {"<<", "<<-"}:
                frame.literal = False
    frame = frames[0]
    if len(frames) != 1 or frame.quote:
        return []
    frame.finish_word()
    if frame.redirect or frame.pending:
        return []
    frame.finish_command()
    groups.append(frame.commands)
    return groups
