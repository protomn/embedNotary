#pragma once

namespace runclock
{
    /// anything with lock()/unlock()
    /// std::mutex on a desktop, RTOS mutex/critical-section guard on an MCU
    template <class L>
    concept Lockable = requires(L& lock)
    {
        lock.lock();
        lock.unlock();
    };

    /// if a recorder is used from exactly one execution context, no mutual exclusion at all
    struct NullLock
    {
        constexpr void lock() noexcept {}
        constexpr void unlock() noexcept {}
    };

    /// an RAII guard, to be used in place of std::lock_guard to
    /// account for absence on <mutex> on some platforms
    /// unlock() assumed to not throw
    template <Lockable L>
    class [[nodiscard]] ScopedLock
    {
        public:
            explicit ScopedLock(L& lock) noexcept(noexcept(lock.lock())) : lock_(lock) { lock_.lock(); }
            ~ScopedLock() { lock_.unlock(); }

            ScopedLock(const ScopedLock&) = delete;
            ScopedLock& operator=(const ScopedLock&) = delete;

        private:
            L& lock_;
    };
}   // namespace runclock
