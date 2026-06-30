import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';

import { Login } from '../components/auth/Login';
import {
  getCurrentUser,
  createTicTacToeGame,
  listTicTacToeGames,
  getTicTacToeGame,
  makeTicTacToeMove,
  quitTicTacToeGame,
} from '../lib/api';
import type { User, TicTacToeGameStatus } from '../types';

function getStatusDisplay(status: TicTacToeGameStatus): { label: string; color: string } {
  switch (status) {
    case 'active':
      return { label: 'Playing', color: 'bg-blue-100 text-blue-700' };
    case 'human_won':
      return { label: 'You Won! 🎉', color: 'bg-emerald-100 text-emerald-700' };
    case 'ai_won':
      return { label: 'AI Won', color: 'bg-red-100 text-red-700' };
    case 'draw':
      return { label: 'Draw', color: 'bg-amber-100 text-amber-700' };
    case 'human_quit':
      return { label: 'You Quit', color: 'bg-slate-100 text-slate-700' };
    default:
      return { label: 'Unknown', color: 'bg-gray-100 text-gray-700' };
  }
}

export function TicTacToePage() {
  const queryClient = useQueryClient();
  const [currentUser, setCurrentUser] = useState<User | null>(null);
  const [activeGameId, setActiveGameId] = useState<string | null>(null);
  const [isCreatingGame, setIsCreatingGame] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { data: currentUserData, isLoading: isLoadingCurrentUser } = useQuery({
    queryKey: ['current-user'],
    queryFn: getCurrentUser,
    retry: false,
    refetchOnWindowFocus: false,
  });

  const activeUser = currentUser ?? currentUserData ?? null;

  const { data: games = [], refetch: refetchGames } = useQuery({
    queryKey: ['tic-tac-toe-games'],
    queryFn: listTicTacToeGames,
    enabled: !!activeUser,
    refetchOnWindowFocus: false,
  });

  const { data: activeGame } = useQuery({
    queryKey: ['tic-tac-toe-game', activeGameId],
    queryFn: async () => (activeGameId ? getTicTacToeGame(activeGameId) : null),
    enabled: !!activeGameId,
    refetchOnWindowFocus: false,
  });

  const handleLogin = (user: User) => {
    setCurrentUser(user);
    queryClient.setQueryData(['current-user'], user);
  };

  const handleNewGame = async () => {
    if (!activeUser) return;

    setIsCreatingGame(true);
    setError(null);

    try {
      const newGame = await createTicTacToeGame();
      setActiveGameId(newGame.game_id);
      await refetchGames();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create game');
    } finally {
      setIsCreatingGame(false);
    }
  };

  const handleCellClick = async (position: number) => {
    if (!activeGame || activeGame.game_status !== 'active' || activeGame.current_player !== 'human') {
      return;
    }

    if (activeGame.board[position] !== '') {
      setError('Cell is already occupied');
      return;
    }

    setError(null);

    try {
      const response = await makeTicTacToeMove(activeGame.game_id, position);
      queryClient.setQueryData(['tic-tac-toe-game', activeGameId], response.game);
      await refetchGames();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to make move');
    }
  };

  const handleQuit = async () => {
    if (!activeGame) return;

    try {
      const updatedGame = await quitTicTacToeGame(activeGame.game_id);
      queryClient.setQueryData(['tic-tac-toe-game', activeGameId], updatedGame);
      await refetchGames();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to quit game');
    }
  };

  if (isLoadingCurrentUser && !activeUser) {
    return (
      <div className="flex h-screen items-center justify-center bg-linear-to-br from-gray-900 to-gray-800">
        <p className="text-sm text-gray-300">Loading session...</p>
      </div>
    );
  }

  if (!activeUser) {
    return <Login onSuccess={handleLogin} />;
  }

  return (
    <div className="min-h-screen bg-slate-100 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex w-full max-w-6xl items-center justify-between gap-4 px-4 py-4 md:px-6">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wide text-blue-600">Project 11</p>
            <h1 className="text-2xl font-semibold text-slate-900">Tic Tac Toe Agent</h1>
            <p className="mt-1 text-sm text-slate-600">Play against an AI opponent powered by LLM.</p>
          </div>
          <a
            href="/"
            className="inline-flex h-fit items-center gap-2 rounded-md bg-slate-800 px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-slate-700"
          >
            ← Return
          </a>
        </div>
      </header>

      <main className="mx-auto grid w-full max-w-6xl gap-6 px-4 py-6 md:px-6 lg:grid-cols-[280px_minmax(0,1fr)]">
        <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h2 className="mb-3 text-sm font-semibold text-slate-700">Games</h2>
          <button
            onClick={handleNewGame}
            disabled={isCreatingGame}
            className="mb-4 w-full rounded-md bg-blue-600 px-3 py-2 text-sm font-semibold text-white transition-colors hover:bg-blue-700 disabled:bg-blue-300"
          >
            {isCreatingGame ? 'Starting...' : '+ New Game'}
          </button>

          <div className="space-y-2">
            {games.length === 0 ? (
              <p className="text-sm text-slate-500">No games yet</p>
            ) : (
              games.map((game) => (
                <button
                  key={game.game_id}
                  onClick={() => setActiveGameId(game.game_id)}
                  className={`block w-full rounded-lg px-3 py-2 text-left text-sm transition-colors ${
                    activeGameId === game.game_id
                      ? 'bg-blue-600 text-white'
                      : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                  }`}
                >
                  <p className="font-medium truncate">Game {game.game_id.slice(0, 8)}</p>
                  <p className="text-xs text-slate-500">
                    {game.game_status === 'active' ? 'Playing' : game.game_status}
                  </p>
                </button>
              ))
            )}
          </div>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm md:p-6">
          {!activeGame ? (
            <div className="flex h-96 flex-col items-center justify-center gap-2">
              <p className="text-center text-slate-600">Create or select a game to start playing.</p>
            </div>
          ) : (
            <div className="flex flex-col gap-6">
              {/* Status Bar */}
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <div className="mb-2 flex items-center gap-2">
                    <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">Status</span>
                    <span
                      className={`rounded-full px-3 py-1 text-sm font-semibold ${getStatusDisplay(activeGame.game_status).color}`}
                    >
                      {getStatusDisplay(activeGame.game_status).label}
                    </span>
                  </div>
                  {activeGame.game_status === 'active' && (
                    <p className="text-sm text-slate-600">
                      {activeGame.current_player === 'human' ? "It's your turn (X)" : 'AI is thinking (O)...'}
                    </p>
                  )}
                </div>
                {activeGame.game_status === 'active' && (
                  <button
                    onClick={handleQuit}
                    className="rounded-md border border-red-300 bg-red-50 px-4 py-2 text-sm font-semibold text-red-700 transition-colors hover:bg-red-100"
                  >
                    Quit
                  </button>
                )}
              </div>

              {/* Game Board */}
              <div className="flex justify-center">
                <div className="inline-grid grid-cols-3 gap-2">
                  {activeGame.board.map((cell, idx) => (
                    <button
                      key={idx}
                      onClick={() => handleCellClick(idx)}
                      disabled={activeGame.game_status !== 'active' || cell !== ''}
                      className={`flex h-20 w-20 items-center justify-center rounded-lg border-2 text-2xl font-bold transition-all ${
                        cell === 'X'
                          ? 'border-blue-500 bg-blue-50 text-blue-700'
                          : cell === 'O'
                            ? 'border-red-500 bg-red-50 text-red-700'
                            : 'border-slate-300 bg-white hover:border-slate-500 disabled:cursor-not-allowed disabled:opacity-50'
                      }`}
                    >
                      {cell}
                    </button>
                  ))}
                </div>
              </div>

              {/* AI Last Move */}
              {activeGame.last_ai_move !== null && activeGame.ai_reasoning && (
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
                  <p className="text-sm font-semibold text-amber-900">AI's Last Move:</p>
                  <p className="mt-1 text-sm text-amber-800">{activeGame.ai_reasoning}</p>
                </div>
              )}

              {/* Game Stats */}
              <div className="grid grid-cols-2 gap-3">
                <div className="rounded-lg bg-slate-100 p-3">
                  <p className="text-xs text-slate-500">Your Moves</p>
                  <p className="text-2xl font-semibold text-blue-700">{activeGame.human_move_count}</p>
                </div>
                <div className="rounded-lg bg-slate-100 p-3">
                  <p className="text-xs text-slate-500">AI Moves</p>
                  <p className="text-2xl font-semibold text-red-700">{activeGame.ai_move_count}</p>
                </div>
              </div>

              {/* Error message */}
              {error && (
                <div className="rounded-lg border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</div>
              )}
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
