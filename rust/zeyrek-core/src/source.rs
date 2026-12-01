//! Reads the graph files, `morphotactics.txt` and `morphotactics-informal.txt`.
//!
//! The format is described in `zeyrek/graph_source.py`, which reads the same files
//! for the Python analyzer. This only parses them; `graph.rs` builds the graph.

pub enum Expression {
    And(Box<Expression>, Box<Expression>),
    Or(Box<Expression>, Box<Expression>),
    Not(Box<Expression>),
    Name(String),
    Call(String, Vec<Argument>),
}

pub enum Argument {
    Name(String),
    String(String),
}

pub struct TransitionDefinition {
    pub target: String,
    pub template: String,
    pub condition: Option<Expression>,
    pub line: usize,
}

pub enum Statement {
    State {
        name: String,
        morpheme: String,
        terminal: bool,
        derivative: bool,
        pos_root: bool,
        id: String,
        line: usize,
    },
    Condition {
        name: String,
        expression: Expression,
        line: usize,
    },
    Transitions {
        sources: Vec<String>,
        transitions: Vec<TransitionDefinition>,
    },
    Copy {
        source: String,
        target: String,
        line: usize,
    },
    Remove {
        morpheme: String,
        source: String,
        line: usize,
    },
}

#[derive(Clone, Debug, PartialEq)]
enum Token {
    Symbol(&'static str),
    String(String),
    Name(String),
}

fn strip_comment(line: &str) -> &str {
    let mut in_string = false;
    for (i, c) in line.char_indices() {
        match c {
            '"' => in_string = !in_string,
            '#' if !in_string => return &line[..i],
            _ => {}
        }
    }
    line
}

/// Each statement's text and line number, with the lines of an open parenthesis
/// joined.
fn logical_lines(text: &str) -> Result<Vec<(String, usize)>, String> {
    let mut lines = Vec::new();
    let (mut pending, mut start, mut depth) = (String::new(), 0, 0i32);
    for (index, line) in text.lines().enumerate() {
        let line = strip_comment(line).trim();
        if pending.is_empty() && line.is_empty() {
            continue;
        }
        if pending.is_empty() {
            start = index + 1;
        } else {
            pending.push(' ');
        }
        pending.push_str(line);
        depth += line.matches('(').count() as i32 - line.matches(')').count() as i32;
        if depth <= 0 {
            lines.push((std::mem::take(&mut pending), start));
            depth = 0;
        }
    }
    if !pending.is_empty() {
        return Err(format!("line {start}: a parenthesis isn't closed"));
    }
    Ok(lines)
}

struct Tokens {
    tokens: Vec<Token>,
    position: usize,
    line: usize,
}

fn is_word(c: char) -> bool {
    c.is_alphanumeric() || c == '_'
}

impl Tokens {
    fn new(text: &str, line: usize) -> Result<Tokens, String> {
        let mut tokens = Vec::new();
        let mut rest = text.trim_start();
        while !rest.is_empty() {
            if let Some(after) = rest.strip_prefix("->") {
                tokens.push(Token::Symbol("->"));
                rest = after;
            } else if let Some(symbol) = ["(", ")", ",", "="].iter().find(|s| rest.starts_with(**s))
            {
                tokens.push(Token::Symbol(symbol));
                rest = &rest[1..];
            } else if let Some(after) = rest.strip_prefix('"') {
                let Some(end) = after.find('"') else {
                    return Err(format!("line {line}: a string isn't closed"));
                };
                tokens.push(Token::String(after[..end].to_owned()));
                rest = &after[end + 1..];
            } else {
                let end = rest.find(|c: char| !is_word(c)).unwrap_or(rest.len());
                if end == 0 {
                    return Err(format!("line {line}: can't read {rest:?}"));
                }
                tokens.push(Token::Name(rest[..end].to_owned()));
                rest = &rest[end..];
            }
            rest = rest.trim_start();
        }
        Ok(Tokens {
            tokens,
            position: 0,
            line,
        })
    }

    fn error<T>(&self, message: impl std::fmt::Display) -> Result<T, String> {
        Err(format!("line {}: {message}", self.line))
    }

    fn peek(&self) -> Option<&Token> {
        self.tokens.get(self.position)
    }

    fn next(&mut self) -> Result<Token, String> {
        match self.tokens.get(self.position) {
            Some(token) => {
                self.position += 1;
                Ok(token.clone())
            }
            None => self.error("the statement ends too early"),
        }
    }

    fn name(&mut self) -> Result<String, String> {
        match self.next()? {
            Token::Name(name) => Ok(name),
            other => self.error(format!("expected a name, found {other:?}")),
        }
    }

    fn keyword(&mut self, word: &str) -> Result<(), String> {
        match self.next()? {
            Token::Name(name) if name == word => Ok(()),
            other => self.error(format!("expected {word}, found {other:?}")),
        }
    }

    fn symbol(&mut self, symbol: &str) -> Result<(), String> {
        match self.next()? {
            Token::Symbol(s) if s == symbol => Ok(()),
            other => self.error(format!("expected {symbol}, found {other:?}")),
        }
    }

    fn accept(&mut self, token: &Token) -> bool {
        if self.peek() == Some(token) {
            self.position += 1;
            true
        } else {
            false
        }
    }

    fn accept_word(&mut self, word: &str) -> bool {
        self.accept(&Token::Name(word.to_owned()))
    }

    fn done(&self) -> Result<(), String> {
        match self.peek() {
            None => Ok(()),
            Some(token) => self.error(format!("unexpected {token:?}")),
        }
    }

    fn expression(&mut self) -> Result<Expression, String> {
        let mut left = self.conjunction()?;
        while self.accept_word("or") {
            left = Expression::Or(Box::new(left), Box::new(self.conjunction()?));
        }
        Ok(left)
    }

    fn conjunction(&mut self) -> Result<Expression, String> {
        let mut left = self.operand()?;
        while self.accept_word("and") {
            left = Expression::And(Box::new(left), Box::new(self.operand()?));
        }
        Ok(left)
    }

    fn operand(&mut self) -> Result<Expression, String> {
        if self.accept_word("not") {
            return Ok(Expression::Not(Box::new(self.operand()?)));
        }
        if self.accept(&Token::Symbol("(")) {
            let inner = self.expression()?;
            self.symbol(")")?;
            return Ok(inner);
        }
        let name = self.name()?;
        if !self.accept(&Token::Symbol("(")) {
            return Ok(Expression::Name(name));
        }
        let mut arguments = Vec::new();
        while !self.accept(&Token::Symbol(")")) {
            if !arguments.is_empty() {
                self.symbol(",")?;
            }
            arguments.push(match self.next()? {
                Token::Name(name) => Argument::Name(name),
                Token::String(string) => Argument::String(string),
                other => return self.error(format!("expected an argument, found {other:?}")),
            });
        }
        Ok(Expression::Call(name, arguments))
    }
}

pub fn parse(text: &str) -> Result<Vec<Statement>, String> {
    let mut statements = Vec::new();
    for (text, line) in logical_lines(text)? {
        let mut tokens = Tokens::new(&text, line)?;
        if tokens.accept(&Token::Symbol("->")) {
            let target = tokens.name()?;
            let template = match tokens.peek() {
                Some(Token::String(template)) => {
                    let template = template.clone();
                    tokens.position += 1;
                    template
                }
                _ => String::new(),
            };
            let condition = if tokens.accept_word("if") {
                Some(tokens.expression()?)
            } else {
                None
            };
            tokens.done()?;
            let Some(Statement::Transitions { transitions, .. }) = statements.last_mut() else {
                return tokens.error("a transition must follow `from`");
            };
            transitions.push(TransitionDefinition {
                target,
                template,
                condition,
                line,
            });
            continue;
        }
        let word = tokens.name()?;
        let statement = match word.as_str() {
            "state" => {
                let name = tokens.name()?;
                let morpheme = tokens.name()?;
                let (mut terminal, mut derivative, mut pos_root) = (false, false, false);
                let mut id = name.clone();
                while tokens.peek().is_some() {
                    match tokens.name()?.as_str() {
                        "terminal" => terminal = true,
                        "derivative" => derivative = true,
                        "pos_root" => pos_root = true,
                        "id" => {
                            tokens.symbol("=")?;
                            id = tokens.name()?;
                        }
                        flag => return tokens.error(format!("unknown flag {flag:?}")),
                    }
                }
                Statement::State {
                    name,
                    morpheme,
                    terminal,
                    derivative,
                    pos_root,
                    id,
                    line,
                }
            }
            "condition" => {
                let name = tokens.name()?;
                tokens.symbol("=")?;
                let expression = tokens.expression()?;
                tokens.done()?;
                Statement::Condition {
                    name,
                    expression,
                    line,
                }
            }
            "from" => {
                let mut sources = vec![tokens.name()?];
                while tokens.accept(&Token::Symbol(",")) {
                    sources.push(tokens.name()?);
                }
                tokens.done()?;
                Statement::Transitions {
                    sources,
                    transitions: Vec::new(),
                }
            }
            "copy" => {
                let source = tokens.name()?;
                tokens.keyword("to")?;
                let target = tokens.name()?;
                tokens.done()?;
                Statement::Copy {
                    source,
                    target,
                    line,
                }
            }
            "remove" => {
                let morpheme = tokens.name()?;
                tokens.keyword("from")?;
                let source = tokens.name()?;
                tokens.done()?;
                Statement::Remove {
                    morpheme,
                    source,
                    line,
                }
            }
            _ => return tokens.error(format!("unknown statement {word:?}")),
        };
        statements.push(statement);
    }
    Ok(statements)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn statements_and_precedence() {
        let statements = parse(
            "state noun_S Noun pos_root # a comment\n\
             condition c = a or (b and\n  not c) and d\n\
             from noun_S, x_S\n  -> a3pl_S \"lAr\" if c\n  -> a3sg_S\n",
        )
        .unwrap();
        assert_eq!(statements.len(), 3);
        let Statement::Condition { expression, .. } = &statements[1] else {
            panic!()
        };
        // a or ((b and not c) and d)
        let Expression::Or(_, right) = expression else {
            panic!()
        };
        assert!(matches!(**right, Expression::And(_, _)));
        let Statement::Transitions {
            sources,
            transitions,
        } = &statements[2]
        else {
            panic!()
        };
        assert_eq!(sources, &["noun_S", "x_S"]);
        assert_eq!(transitions[0].template, "lAr");
        assert_eq!(transitions[1].line, 6);
    }

    #[test]
    fn errors_have_lines() {
        assert_eq!(
            parse("\n-> x_S").err().unwrap(),
            "line 2: a transition must follow `from`"
        );
        assert_eq!(
            parse("condition c = (a").err().unwrap(),
            "line 1: a parenthesis isn't closed"
        );
    }
}
